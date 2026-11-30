import psycopg2
from psycopg2.extras import execute_values
import json
import os
import pandas as pd
import streamlit as st
from datetime import timedelta

from utils.table_system_logging import logging

# import uuid
# def generate_random_string(length=8):
#     return str(uuid.uuid4()).replace('-', '')[:length]


class SQLManager(object):

    TABLE_PROPOSITION_TYPES = {
        "Proposition": 0,
        "Tournament": 1,
        "Demo": 2
    }

    # Use the following code to reset the database:
    # # truncate table_propositions cascade;
    # # ALTER SEQUENCE table_propositions_id_seq RESTART;

    def __init__(self):
        # Get PostgreSQL credentials from environment variables
        self._db_host = os.getenv('DB_HOST')
        self._db_name = os.getenv('DB_NAME')
        self._db_user = os.getenv('DB_USER')
        self._db_password = os.getenv('DB_PASSWORD')
        self._db_port = os.getenv('DB_PORT', '5432')
        self._schema = os.getenv('DB_SCHEMA', 'public')

    def get_db_connection(self, use_streamlit_error=True):
        # Initialize the PostgreSQL connection
        try:
            return psycopg2.connect(
                host=self._db_host,
                dbname=self._db_name,
                user=self._db_user,
                password=self._db_password,
                port=self._db_port,
                options=f'-c search_path={self._schema}'
            )
        except psycopg2.OperationalError as e:
            logging.error(f"Error connecting to the database {self._db_host} ({self._db_name}):\n{e}")
            # In background contexts (e.g. the BGG collection sync thread) there is no Streamlit
            # ScriptRunContext, so re-raise instead of trying to render a UI error and stopping.
            if not use_streamlit_error:
                raise
            st.error(f"Error connecting to the database.\n\n"
                     f"Ask Database Administrator to check database connection.\n\n"
                     f"Possible causes:\n\n"
                     f" - Database server is down or unreachable\n"
                     f" - Database connection error\n"
                     f" - Database powered-off due to inactivity\n")
            st.stop()

    # INIT
    def create_tables(self):
        # Create table propositions table if it doesn't exist
        conn = self.get_db_connection()
        c = conn.cursor()

        c.execute(f'''CREATE EXTENSION IF NOT EXISTS citext;''')

        c.execute('''CREATE TABLE IF NOT EXISTS users (
                        id SERIAL PRIMARY KEY,  
                        email CITEXT UNIQUE,
                        username CITEXT UNIQUE,
                        name TEXT,
                        surname TEXT,
                        bgg_username TEXT,
                        telegram_username TEXT,
                        is_admin BOOLEAN DEFAULT FALSE,
                        creation_timestamp_tz timestamptz NULL DEFAULT now(),
                        is_banned BOOLEAN DEFAULT FALSE
                    )
                    ''')

        # create a location table to save both system and user locations: system ones are the one without the user id.
        # Table includes fields are street name, city, house number (if any)
        c.execute('''CREATE TABLE IF NOT EXISTS locations (
                        id SERIAL PRIMARY KEY,
                        user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                        street_name TEXT,
                        city TEXT,
                        house_number TEXT,
                        country TEXT,                        
                        alias TEXT NOT NULL,
                        creation_timestamp_tz timestamptz NULL DEFAULT now(),
                        is_default BOOLEAN DEFAULT FALSE
                    )
                    ''')

        # check if in the "location" table exists a row with is_default = True, if not, create a default location
        c.execute('''SELECT count(*) FROM locations WHERE is_default = TRUE''')
        if c.fetchone()[0] == 0:
            try:
                default_location_alias = os.environ['DEFAULT_LOCATION_ALIAS']
                default_location_country = os.environ['DEFAULT_LOCATION_COUNTRY']
                default_location_city = os.environ['DEFAULT_LOCATION_CITY']
                default_location_street_name = os.environ['DEFAULT_LOCATION_STREEN_NAME']
                default_location_street_number = os.environ['DEFAULT_LOCATION_STREEN_NUMBER']
                c.execute(f'''
                            INSERT INTO locations (street_name, city, house_number, country, alias, is_default)
                            VALUES (%s, %s, %s, %s, %s, TRUE)
                        ''',
                    (
                        default_location_street_name,
                        default_location_city,
                        default_location_street_number,
                        default_location_country,
                        default_location_alias
                    )
                )
            except KeyError:
                raise AttributeError("Please set the environment variables for the default location: "
                                     "DEFAULT_LOCATION_ALIAS, DEFAULT_LOCATION_COUNTRY, DEFAULT_LOCATION_CITY, "
                                     "DEFAULT_LOCATION_STREEN_NAME, DEFAULT_LOCATION_STREEN_NUMBER")

        # Create a new table if not exists named table_proposition_types with ID (PK) and name (TEXT)
        c.execute('''CREATE TABLE IF NOT EXISTS table_proposition_types (
                        id SERIAL PRIMARY KEY,
                        name TEXT
                )''')
        # Insert the table proposition types if not exists: check the number of rows and if 0 insert the default ones
        # NB: use a single instruction to insert all the values at once and insert ID and name according to the TABLE_PROPOSITION_TYPES dict
        c.execute('''SELECT count(*) FROM table_proposition_types''')
        if c.fetchone()[0] == 0:
            for proposition_type, id_ in SQLManager.TABLE_PROPOSITION_TYPES.items():
                c.execute('''INSERT INTO table_proposition_types (id, name) VALUES (%s, %s)''', (id_, proposition_type))

        # Create events table to store calendar events
        # NB: it must be created before table_propositions, which references it (table_propositions.event_id)
        c.execute('''CREATE TABLE IF NOT EXISTS events (
                        id SERIAL PRIMARY KEY,
                        title TEXT NOT NULL,
                        description TEXT,
                        start_date DATE NOT NULL,
                        start_time TIME,
                        end_date DATE NOT NULL,
                        end_time TIME,
                        location_id INTEGER REFERENCES locations(id) ON DELETE SET NULL,
                        created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        telegram_sent BOOLEAN DEFAULT FALSE,
                        telegram_message_id INTEGER,
                        creation_timestamp_tz timestamptz NULL DEFAULT now(),
                        time_slots TEXT[] DEFAULT '{}',
                        event_page_link TEXT,
                        event_image_link TEXT
                    )''')

        c.execute('''CREATE TABLE IF NOT EXISTS table_propositions (
                        id SERIAL PRIMARY KEY,
                        game_name TEXT,
                        max_players INTEGER,
                        date DATE,
                        time TIME,
                        duration INTEGER,
                        notes TEXT,
                        bgg_game_id INTEGER, 
                        proposed_by_user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                        location_id INTEGER REFERENCES locations(id) ON DELETE SET NULL,
                        expansions JSONB DEFAULT '[]',
                        creation_timestamp_tz timestamptz NULL DEFAULT now(),
                        type_id INTEGER REFERENCES table_proposition_types(id) ON DELETE SET NULL,
                        -- when set, the table location is inherited from the event and location_id is kept NULL;
                        -- when NULL, location_id holds the manually chosen location
                        event_id INTEGER REFERENCES events(id) ON DELETE SET NULL
                    )''')

        c.execute('''CREATE TABLE IF NOT EXISTS joined_players (
                        id SERIAL PRIMARY KEY,
                        table_id INTEGER REFERENCES table_propositions(id) ON DELETE CASCADE,
                        user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                        creation_timestamp_tz timestamptz NULL DEFAULT now(),
                        UNIQUE(table_id, user_id)
                    )''')

        c.execute('''CREATE OR REPLACE FUNCTION check_max_players()
                     RETURNS trigger
                     LANGUAGE plpgsql
                    AS $function$
                        DECLARE
                            current_player_count INTEGER;
                            max_players_allowed INTEGER;
                        BEGIN
                            -- Get the current count of players joined for this table
                            SELECT COUNT(*)
                            INTO current_player_count
                            FROM joined_players
                            WHERE table_id = NEW.table_id;
                            
                            -- Get the max_players allowed for this table
                            SELECT max_players
                            INTO max_players_allowed
                            FROM table_propositions
                            WHERE id = NEW.table_id;
                            
                            -- Check if adding another player exceeds max_players
                            IF current_player_count + 1 > max_players_allowed THEN
                                RAISE EXCEPTION 'Maximum number of players exceeded for this table';
                            END IF;
                            
                            RETURN NEW;
                        END;
                    $function$
                    ;
                    ''')

        c.execute(f'''DO $$
                    BEGIN
                        -- Check if the trigger already exists in information_schema.triggers
                        IF NOT EXISTS (
                            SELECT 1
                            FROM information_schema.triggers
                            WHERE trigger_name = 'before_insert_or_update_joined_players' and event_object_schema = '{self._schema}'
                        ) THEN
                            -- Create the trigger if it doesn't exist
                            CREATE TRIGGER before_insert_or_update_joined_players
                            BEFORE INSERT OR UPDATE ON joined_players
                            FOR EACH ROW
                            EXECUTE FUNCTION check_max_players();
                        END IF;
                    END $$;
                    ''')

        # Owned games collected from BGG for each user (see utils/bgg_collection_sync.py).
        # One row per (user, owned game). The natural key (user_id, bgg_game_id) is the PRIMARY KEY:
        # there is no surrogate id because nothing references a single owned-game row.
        # NB: this DDL is for fresh installs only (CREATE IF NOT EXISTS). Existing databases created
        # with the previous surrogate-id shape must be migrated with the one-shot DDL provided out of
        # band (drop id, promote the composite primary key). See also the TODO about proper migrations.
        c.execute('''CREATE TABLE IF NOT EXISTS owned_games (
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        bgg_game_id INTEGER NOT NULL,
                        name TEXT,
                        year_published INTEGER,
                        thumbnail_url TEXT,
                        subtype TEXT,
                        min_players INTEGER,
                        max_players INTEGER,
                        playing_time INTEGER,
                        num_plays INTEGER,
                        average_rating NUMERIC,
                        last_updated timestamptz NOT NULL DEFAULT now(),
                        PRIMARY KEY (user_id, bgg_game_id)
                    )''')

        # Log of every BGG collection sync job run: when it started/finished and the outcome.
        c.execute('''CREATE TABLE IF NOT EXISTS bgg_collections_sync_log (
                        id SERIAL PRIMARY KEY,
                        started_at timestamptz NOT NULL DEFAULT now(),
                        finished_at timestamptz,
                        status TEXT NOT NULL DEFAULT 'running',
                        users_total INTEGER,
                        users_synced INTEGER,
                        users_failed INTEGER,
                        error TEXT
                    )''')


        conn.commit()
        c.close()
        conn.close()

    # LOCATIONS
    def add_user_location(self, user_id, street_name, city, house_number, country, alias):
        conn = self.get_db_connection()
        c = conn.cursor()

        # Insert the new location
        c.execute(f'''
                    INSERT INTO {self._schema}.locations (user_id, street_name, city, house_number, country, alias)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id
                ''', (user_id, street_name, city, house_number, country, alias)
        )
        _id = c.fetchone()[0]

        conn.commit()
        c.close()
        conn.close()

        return _id

    def update_user_locations(self, locations_df):
        conn = self.get_db_connection()
        c = conn.cursor()

        # UPDATE  the locations for the user
        for index, row in locations_df.iterrows():
            c.execute(f'''
                        UPDATE {self._schema}.locations
                        SET street_name = %s,
                            city = %s,
                            house_number = %s,
                            country = %s,
                            alias = %s
                        WHERE id = %s
                    ''', (row['street_name'], row['city'], row['house_number'], row['country'], row['alias'], row['id'])
            )

        conn.commit()
        c.close()
        conn.close()

    def delete_locations(self, location_ids: list):
        conn = self.get_db_connection()
        c = conn.cursor()

        # DELETE the locations for the user
        for location_id in location_ids:
            c.execute(f'''
                        DELETE FROM {self._schema}.locations
                        WHERE id = %s
                    ''', (location_id,)
            )

        conn.commit()
        c.close()
        conn.close()

    def is_default_location(self, location_id) -> bool:
        conn = self.get_db_connection()
        c = conn.cursor()

        c.execute(f'''
                    SELECT count(*)
                    FROM {self._schema}.locations
                    WHERE id = %s and is_default = TRUE
                ''', (location_id,)
        )
        result = c.fetchone()[0]

        conn.commit()
        c.close()
        conn.close()

        if result == 0:
            return False
        else:
            return True

    def get_default_location(self) -> dict:
        conn = self.get_db_connection()
        c = conn.cursor()

        fields = ['id', 'street_name', 'city', 'house_number', 'country', 'alias', 'user_id', 'is_default']

        c.execute(f'''
                    SELECT {', '.join(fields)}
                    FROM {self._schema}.locations
                    WHERE is_default = TRUE
                '''
        )
        result = c.fetchone()

        c.close()
        conn.close()

        return dict(zip(fields, result))

    def get_user_locations(self, user_id, include_system_ones=False, return_as_df=True):
        conn = self.get_db_connection()
        c = conn.cursor()

        # Get the locations for the user
        if include_system_ones:
            c.execute(f'''
                        SELECT id, street_name, city, house_number, country, alias, user_id, is_default
                        FROM {self._schema}.locations
                        WHERE user_id = %s OR user_id IS NULL
                        ORDER BY id
                    ''', (user_id, )
            )
        else:
            c.execute(f'''
                        SELECT id, street_name, city, house_number, country, alias, user_id, is_default
                        FROM {self._schema}.locations
                        WHERE user_id = %s
                        ORDER BY id
                    ''', (user_id, )
            )

        result = c.fetchall()
        c.close()
        conn.close()

        if return_as_df:
            columns = ['id', 'street_name', 'city', 'house_number', 'country', 'alias', 'user_id', 'is_default']
            result = pd.DataFrame(result, columns=columns)

        return result

    # USERS
    def get_or_create_user(self, email):
        # try to insert into users table a new user with the given email as email, username Null and is_admin false.
        # If, instead, the email is already there, return the user username and is_admin
        username = None
        is_admin = False
        name = None
        surname = None
        bgg_username = None
        telegram_username = None
        is_banned = False

        conn = self.get_db_connection()
        c = conn.cursor()

        # Check if the user exists
        query = f'''
            SELECT 
                id, 
                username, 
                name, 
                surname, 
                bgg_username, 
                telegram_username, 
                is_admin,
                is_banned 
            FROM {self._schema}.users 
            WHERE
                email = %s'''
        # print(query)
        c.execute(query, (email,))

        result = c.fetchone()
        if result:
            _id, username, name, surname, bgg_username, telegram_username, is_admin, is_banned = result
        else:
            # If the user doesn't exist, insert a new user
            c.execute(f'''
                    INSERT INTO {self._schema}.users (email, username, is_admin)
                    VALUES (%s, %s, %s)
                    RETURNING id
                ''', (email, None, False)
            )
            _id = c.fetchone()[0]

        conn.commit()
        c.close()
        conn.close()

        return _id, username, name, surname, bgg_username, telegram_username, is_admin, is_banned

    def set_user(self, email, username, name, surname, bgg_username, telegram_username):
        conn = self.get_db_connection()
        c = conn.cursor()

        # in case the following variables are False/"" will be converted to None
        if not username:
            username = None
        if not name:
            name = None
        if not surname:
            surname = None
        if not bgg_username:
            bgg_username = None
        if not telegram_username:
            telegram_username = None

        try:
            c.execute('''
                    UPDATE users
                    SET username = %s,
                        name = %s,
                        surname = %s,
                        bgg_username = %s,
                        telegram_username = %s
                    WHERE email = %s
                ''', (username, name, surname, bgg_username, telegram_username, email)
            )
        except psycopg2.errors.UniqueViolation:
            raise AttributeError(f"Username {username} already exists. Please choose another one.")
        conn.commit()
        c.close()
        conn.close()

    # TABLES
    def get_table_propositions(self):

        # _vars = []
        # if joined_by_me:
        #     joined_by_me_clause = "and tp.id in (SELECT table_id FROM joined_players jp1 join users ju1 on (jp1.user_id = ju1.id) WHERE LOWER(ju1.username) = LOWER(%s))"
        #     _vars.append(filter_username)
        # else:
        #     joined_by_me_clause = "and TRUE"
        #
        # if proposed_by_me:
        #     proposed_by_me_clause = " and LOWER(proposing_user.username) = LOWER(%s)"
        #     _vars.append(filter_username)
        # else:
        #     proposed_by_me_clause = "and TRUE"

        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute(
            f'''
                SELECT
                    tp.id,
                    tp.game_name,
                    tp.max_players,
                    tp.date, tp.time,
                    tp.duration,
                    tp.notes,
                    tp.bgg_game_id,
                    tp.proposed_by_user_id,
                    proposing_user.username as proposed_by,
                    proposing_user.email as proposed_by_email,
                    json_agg(joined_user.username) as joined_users,
                    json_agg(joined_user.email) as joined_users_email,
                    json_agg(jp.user_id) as joined_users_id,                    
                    loc.alias as location_alias,                    
                    concat_ws(' ', loc.country, loc.city, loc.street_name, loc.house_number) as location_full_address,   
                    CASE WHEN loc.user_id IS NULL THEN TRUE ELSE FALSE END as is_system_location,
                    coalesce(loc.is_default, FALSE) as is_default_location,
                    expansions,
                    tp.type_id,
                    loc.id as location_id,
                    tp.event_id,
                    ev.title as event_title,
                    ev.start_date as event_start_date,
                    ev.end_date as event_end_date
                FROM
                    table_propositions tp
                    join users proposing_user on proposing_user.id = tp.proposed_by_user_id
                    left join joined_players jp on jp.table_id = tp.id
                    left join users joined_user on joined_user.id = jp.user_id
                    left join events ev on ev.id = tp.event_id
                    -- tables linked to an event inherit the event location, otherwise they use their own one
                    left join locations loc on loc.id = coalesce(ev.location_id, tp.location_id)
                WHERE
                    TRUE
                    -- check if date is in the future with 1 day of margin
                    and tp.date >= current_date - INTERVAL '1 day'
                group by 
                    tp.id,
                    tp.game_name,
                    tp.max_players,
                    tp.date, tp.time,
                    tp.duration,
                    tp.notes,
                    tp.bgg_game_id,
                    tp.proposed_by_user_id,
                    proposing_user.username,
                    proposing_user.email,
                    loc.alias,
                    loc.country, loc.city, loc.street_name, loc.house_number,
                    coalesce(loc.is_default, FALSE),
                    loc.user_id,
                    loc.id,
                    ev.title, ev.start_date, ev.end_date
                order by tp.date, tp.time, tp.id
            '''
        )
        propositions = c.fetchall()
        c.close()
        conn.close()

        return propositions

    def create_proposition(self, selected_game, max_players, date_time, time, duration, notes, bgg_game_id, user_id, join_me_by_default, location_id, expansions, type_id, event_id=None):
        # a table linked to an event inherits the event location: its own location must stay empty
        if event_id is not None:
            location_id = None
        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute('''
                INSERT INTO table_propositions (
                    game_name, 
                    max_players, 
                    date, 
                    time, 
                    duration, 
                    notes, 
                    bgg_game_id, 
                    proposed_by_user_id,
                    location_id,
                    expansions,
                    type_id,
                    event_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
            ''', (
                selected_game,
                max_players,
                date_time.strftime('%Y-%m-%d'),
                time.strftime('%H:%M:%S'),
                duration,
                notes,
                bgg_game_id,
                user_id,
                location_id,
                json.dumps(expansions),
                type_id,
                event_id
            )
        )

        conn.commit()
        last_row_id = c.fetchone()[0]

        if join_me_by_default:
            self.join_table(last_row_id, user_id)

        c.close()
        conn.close()

        return last_row_id

    def leave_table(self, table_id, joined_player_id):
        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute(
            '''DELETE FROM joined_players WHERE table_id = %s AND user_id = %s''',
            (table_id, joined_player_id)
        )
        conn.commit()
        c.close()
        conn.close()

    def join_table(self, table_id, user_id):
        conn = self.get_db_connection()
        c = conn.cursor()
        try:
            c.execute(
                '''INSERT INTO joined_players (table_id, user_id) VALUES (%s, %s)''',
                (table_id, user_id)
            )
            conn.commit()
        except psycopg2.IntegrityError as e:
            logging.error(str(e))
            raise AttributeError("You have already joined this table.")
        except psycopg2.errors.RaiseException as e:
            logging.error(str(e))
            raise AttributeError("Maximum number of players exceeded for this table")
        finally:
            c.close()
            conn.close()

    def delete_proposition(self, table_id):
        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute(
            '''DELETE FROM joined_players WHERE table_id = %s''',
            (table_id,)
        )
        c.execute(
            '''DELETE FROM table_propositions WHERE id = %s''',
            (table_id,)
        )
        conn.commit()
        c.close()
        conn.close()

    def update_table_proposition(self, table_id, game_name, max_players, date, time, duration, notes, bgg_game_id, location_id, expansions, proposition_type_id, event_id=None):
        # a table linked to an event inherits the event location: its own location must stay empty
        if event_id is not None:
            location_id = None
        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute(
            '''
                UPDATE table_propositions
                SET game_name = %s,
                    max_players = %s,
                    date = %s,
                    time = %s,
                    duration = %s,
                    notes = %s,
                    bgg_game_id = %s,
                    location_id = %s,
                    expansions = %s,
                    type_id = %s,
                    event_id = %s
                WHERE id = %s
            ''',
            (game_name, max_players, date, time, duration, notes, bgg_game_id, location_id, json.dumps(expansions), proposition_type_id, event_id, table_id)
        )
        conn.commit()
        c.close()
        conn.close()

    # OWNED GAMES (BGG collection sync)
    def get_users_with_bgg_username(self, use_streamlit_error=True):
        """Return the list of users that have a BGG username set, as (user_id, username, bgg_username).

        Used by the background BGG collection sync job to know which collections to fetch.
        """
        conn = self.get_db_connection(use_streamlit_error=use_streamlit_error)
        c = conn.cursor()
        c.execute(f'''
                    SELECT u.id, u.username, u.bgg_username, max(og.last_updated) last_updated 
                    FROM {self._schema}.users u left join {self._schema}.owned_games og on u.id = og.user_id
                    WHERE bgg_username IS NOT NULL AND TRIM(bgg_username) <> ''
                    GROUP BY u.id, u.username, u.bgg_username
                    ORDER BY 4 desc
                ''')
        result = c.fetchall()
        c.close()
        conn.close()
        return result

    def replace_owned_games(self, user_id, games: list, use_streamlit_error=True):
        """Differentially sync the owned games of a user.

        ``games`` is a list of dicts with keys: bgg_game_id, name, year_published, thumbnail_url,
        subtype, min_players, max_players, playing_time, num_plays, average_rating.

        Instead of deleting and re-inserting the whole collection on every run (which produces a lot
        of dead tuples / bloat), this:
          1. bulk-upserts the current games but updates a row ONLY when a value actually changed
             (``IS DISTINCT FROM`` guard), so unchanged rows create no new version;
          2. deletes only the games the user no longer owns.
        ``last_updated`` is therefore the timestamp of the last *change* of that specific game; the
        "when did the sync run" information lives in ``bgg_collections_sync_log`` instead.

        Everything runs in a single transaction so the collection is never left partially updated.
        """
        conn = self.get_db_connection(use_streamlit_error=use_streamlit_error)
        c = conn.cursor()
        try:
            # NB: ``games`` is expected to be already deduplicated by bgg_game_id (see
            # get_bgg_owned_games), otherwise a single INSERT ... ON CONFLICT would fail trying to
            # touch the same (user_id, bgg_game_id) twice.
            rows = [
                (
                    user_id,
                    game.get('bgg_game_id'),
                    game.get('name'),
                    game.get('year_published'),
                    game.get('thumbnail_url'),
                    game.get('subtype'),
                    game.get('min_players'),
                    game.get('max_players'),
                    game.get('playing_time'),
                    game.get('num_plays'),
                    game.get('average_rating'),
                )
                for game in games
                if game.get('bgg_game_id') is not None
            ]

            if rows:
                execute_values(
                    c,
                    f'''
                    INSERT INTO {self._schema}.owned_games (
                        user_id, bgg_game_id, name, year_published, thumbnail_url, subtype,
                        min_players, max_players, playing_time, num_plays, average_rating
                    ) VALUES %s
                    ON CONFLICT (user_id, bgg_game_id) DO UPDATE SET
                        name = EXCLUDED.name,
                        year_published = EXCLUDED.year_published,
                        thumbnail_url = EXCLUDED.thumbnail_url,
                        subtype = EXCLUDED.subtype,
                        min_players = EXCLUDED.min_players,
                        max_players = EXCLUDED.max_players,
                        playing_time = EXCLUDED.playing_time,
                        num_plays = EXCLUDED.num_plays,
                        average_rating = EXCLUDED.average_rating,
                        last_updated = now()
                    -- average_rating is compared rounded to 1 decimal, so sub-decimal BGG wobble
                    -- (e.g. 8.1 -> 8.1001) does NOT trigger an update, while 8.1 -> 7.9 does.
                    WHERE (
                        owned_games.name, owned_games.year_published, owned_games.thumbnail_url,
                        owned_games.subtype, owned_games.min_players, owned_games.max_players,
                        owned_games.playing_time, owned_games.num_plays, round(owned_games.average_rating, 1)
                    ) IS DISTINCT FROM (
                        EXCLUDED.name, EXCLUDED.year_published, EXCLUDED.thumbnail_url,
                        EXCLUDED.subtype, EXCLUDED.min_players, EXCLUDED.max_players,
                        EXCLUDED.playing_time, EXCLUDED.num_plays, round(EXCLUDED.average_rating::numeric, 1)
                    )
                    ''',
                    rows
                )

            # Remove games the user no longer owns (or every row if the collection is now empty).
            current_ids = [r[1] for r in rows]
            if current_ids:
                c.execute(
                    f'''DELETE FROM {self._schema}.owned_games
                        WHERE user_id = %s AND bgg_game_id <> ALL(%s)''',
                    (user_id, current_ids)
                )
            else:
                c.execute(f'''DELETE FROM {self._schema}.owned_games WHERE user_id = %s''', (user_id,))

            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            c.close()
            conn.close()

    # BGG COLLECTION SYNC LOG
    def start_sync_log(self, users_total, use_streamlit_error=True):
        """Insert a 'running' row for a starting sync job and return its id."""
        conn = self.get_db_connection(use_streamlit_error=use_streamlit_error)
        c = conn.cursor()
        c.execute(
            f'''INSERT INTO {self._schema}.bgg_collections_sync_log (users_total, status)
                VALUES (%s, 'running') RETURNING id''',
            (users_total,)
        )
        log_id = c.fetchone()[0]
        conn.commit()
        c.close()
        conn.close()
        return log_id

    def finish_sync_log(self, log_id, status, users_synced=None, users_failed=None, error=None,
                        use_streamlit_error=True):
        """Mark a sync job row as finished with its outcome."""
        conn = self.get_db_connection(use_streamlit_error=use_streamlit_error)
        c = conn.cursor()
        c.execute(
            f'''UPDATE {self._schema}.bgg_collections_sync_log
                SET finished_at = now(), status = %s, users_synced = %s, users_failed = %s, error = %s
                WHERE id = %s''',
            (status, users_synced, users_failed, error, log_id)
        )
        conn.commit()
        c.close()
        conn.close()

    def get_last_completed_sync(self):
        """Return the most recent completed sync job as a dict, or None if there is none yet."""
        conn = self.get_db_connection()
        c = conn.cursor()
        fields = ['id', 'started_at', 'finished_at', 'users_total', 'users_synced', 'users_failed']
        c.execute(
            f'''SELECT {', '.join(fields)}
                FROM {self._schema}.bgg_collections_sync_log
                WHERE status = 'completed' AND finished_at IS NOT NULL
                ORDER BY finished_at DESC
                LIMIT 1'''
        )
        row = c.fetchone()
        c.close()
        conn.close()
        return dict(zip(fields, row)) if row else None

    def get_all_owned_games(self, return_as_df=True):
        """Return every owned game across all users, joined with the owner details.

        Used by the "Owned Games" page to let anyone browse/filter the aggregated collection.
        """
        conn = self.get_db_connection()
        c = conn.cursor()
        columns = [
            'owner_user_id',
            'owner_username',
            'owner_bgg_username',
            'bgg_game_id',
            'name',
            'year_published',
            'thumbnail_url',
            'subtype',
            'min_players',
            'max_players',
            'playing_time',
            'num_plays',
            'average_rating',
            'last_updated'
        ]
        c.execute(f'''
                    SELECT
                        u.id AS owner_user_id,
                        u.username AS owner_username,
                        u.bgg_username AS owner_bgg_username,
                        og.bgg_game_id,
                        og.name,
                        og.year_published,
                        og.thumbnail_url,
                        og.subtype,
                        og.min_players,
                        og.max_players,
                        og.playing_time,
                        og.num_plays,
                        og.average_rating,
                        og.last_updated
                    FROM {self._schema}.owned_games og
                    JOIN {self._schema}.users u ON u.id = og.user_id
                    ORDER BY og.name, u.username
                ''')
        result = c.fetchall()
        c.close()
        conn.close()

        if return_as_df:
            result = pd.DataFrame(result, columns=columns)
        return result

    # EVENTS
    def create_event(
            self,
            title,
            description,
            start_date,
            start_time,
            end_date,
            end_time,
            location_id,
            created_by_user_id,
            telegram_sent=False,
            telegram_message_id=None,
            time_slots=None,
            event_page_link=None,
            event_image_link=None
    ):
        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute('''
                INSERT INTO events (
                    title,
                    description,
                    start_date,
                    start_time,
                    end_date,
                    end_time,
                    location_id,
                    created_by_user_id,
                    telegram_sent,
                    telegram_message_id,
                    time_slots,
                    event_page_link,
                    event_image_link
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
            ''', (
                title,
                description,
                start_date.strftime('%Y-%m-%d') if hasattr(start_date, 'strftime') else start_date,
                start_time.strftime('%H:%M:%S') if hasattr(start_time, 'strftime') else start_time,
                end_date.strftime('%Y-%m-%d') if hasattr(end_date, 'strftime') else end_date,
                end_time.strftime('%H:%M:%S') if hasattr(end_time, 'strftime') else end_time,
                location_id,
                created_by_user_id,
                telegram_sent,
                telegram_message_id,
                time_slots if time_slots is not None else [],
                event_page_link,
                event_image_link
            )
        )
        conn.commit()
        last_row_id = c.fetchone()[0]
        c.close()
        conn.close()
        return last_row_id

    def get_upcoming_events(self, days_ahead=360, explode_days=False, only_default_location: bool = False, as_df: bool = False) -> list[dict] | pd.DataFrame:
        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute(f'''
            SELECT
                e.id,
                e.title,
                e.description,
                e.start_date,
                e.start_time,
                e.end_date,
                e.end_time,
                e.location_id,
                loc.alias as location_alias,
                e.created_by_user_id,
                u.username as created_by_username,
                e.telegram_sent,
                e.telegram_message_id,
                e.time_slots,
                e.event_page_link,
                e.event_image_link
            FROM events e
                LEFT JOIN locations loc ON loc.id = e.location_id
                LEFT JOIN users u ON u.id = e.created_by_user_id
            WHERE 
                e.end_date >= current_date
                AND e.start_date <= current_date + INTERVAL '%s day'
                { 'AND loc.is_default = TRUE' if only_default_location else '' }
            ORDER BY e.start_date, e.start_time
        ''', (days_ahead,))
        events = c.fetchall()
        c.close()
        conn.close()
        events_dicts = []
        for event in events:
            events_dicts.append({
                "id": event[0],
                "title": event[1],
                "description": event[2],
                "start_date": event[3],
                "start_time": event[4],
                "end_date": event[5],
                "end_time": event[6],
                "location_id": event[7],
                "location_alias": event[8],
                "created_by_user_id": event[9],
                "created_by_username": event[10],
                "telegram_sent": event[11],
                "telegram_message_id": event[12],
                "time_slots": event[13],
                "event_page_link": event[14],
                "event_image_link": event[15]
            })
        if explode_days:
            exploded_events = []
            for event in events_dicts:
                start_date = event["start_date"]
                end_date = event["end_date"]
                current_date = start_date
                while current_date <= end_date:
                    new_event = event.copy()
                    new_event["date"] = current_date
                    exploded_events.append(new_event)
                    current_date += timedelta(days=1)
            if as_df:
                return pd.DataFrame(exploded_events) if exploded_events else pd.DataFrame()
            else:
                return exploded_events
        if as_df:
            return pd.DataFrame(events_dicts) if events_dicts else pd.DataFrame()
        else:
            return events_dicts

    def update_event(
            self,
            event_id,
            title,
            description,
            start_date,
            start_time,
            end_date,
            end_time,
            location_id,
            time_slots=None,
            event_page_link=None,
            event_image_link=None):
        # NB: telegram_sent / telegram_message_id are intentionally NOT updated here and must survive event edits:
        # telegram_sent = a creation notification was REQUESTED (the checkbox in the Events page),
        # telegram_message_id = it was actually sent (NULL if skipped/failed). Use update_event_telegram() to change them.
        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute('''
                UPDATE events
                SET title = %s,
                    description = %s,
                    start_date = %s,
                    start_time = %s,
                    end_date = %s,
                    end_time = %s,
                    location_id = %s,
                    time_slots = %s,
                    event_page_link = %s,
                    event_image_link = %s
                WHERE id = %s
            ''', (
                title,
                description,
                start_date,
                start_time,
                end_date,
                end_time,
                location_id,
                time_slots,
                event_page_link,
                event_image_link,
                event_id
            )
        )
        conn.commit()
        c.close()
        conn.close()

    def count_event_table_propositions(self, event_id) -> int:
        """Return the number of table propositions linked to the given event."""
        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute('''SELECT count(*) FROM table_propositions WHERE event_id = %s''', (event_id,))
        result = c.fetchone()[0]
        c.close()
        conn.close()
        return result

    def delete_event(self, event_id):
        conn = self.get_db_connection()
        c = conn.cursor()
        # Unlink the tables of this event before deleting it, copying the event location into them: otherwise
        # (ON DELETE SET NULL on event_id) they would end up with neither an event nor a location.
        c.execute('''
                UPDATE table_propositions tp
                SET location_id = e.location_id,
                    event_id = NULL
                FROM events e
                WHERE e.id = tp.event_id AND tp.event_id = %s
            ''', (event_id,)
        )
        c.execute('''
                DELETE FROM events
                WHERE id = %s
            ''', (event_id,)
        )
        conn.commit()
        c.close()
        conn.close()

    def update_event_telegram(self, event_id, telegram_sent: bool, telegram_message_id: int):
        conn = self.get_db_connection()
        c = conn.cursor()
        c.execute('''
                UPDATE events
                SET telegram_sent = %s,
                    telegram_message_id = %s
                WHERE id = %s
            ''', (telegram_sent, telegram_message_id, event_id)
        )
        conn.commit()
        c.close()
        conn.close()
