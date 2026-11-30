import streamlit as st
from datetime import datetime, timedelta
import os

import utils.streamlit_utils as stu
from utils.bgg_manager import search_bgg_games, get_bgg_game_info, get_bgg_url
from utils.table_system_location import get_default_location
from utils.table_system_event import get_upcoming_events

DEFAULT_TIME_SLOTS = ["09:00", "14:00", "18:00", "22:00"]
INHERITED_FROM_LABEL = " (inherited from event)"


def format_event_option(event_to_format):
    if event_to_format["start_date"] == event_to_format["end_date"]:
        return f"{event_to_format['title']} ({event_to_format['start_date']}) @ {event_to_format['location_alias'] or 'Unknown'}"
    else:
        return f"{event_to_format['title']} ({event_to_format['start_date']} → {event_to_format['end_date']}) @ {event_to_format['location_alias'] or 'Unknown'}"

# redirect to "User" page if username is not set
stu.redirect_to_user_page_if_username_not_set()

stu.add_title_text(st, frmt="{title}")

st.header("➕ New Proposition", wrap=False)

with st.container(border=True, gap="xxsmall"):
    game_name = st.text_input("✍🏻 Search for Game Name")
    stu.st_write("Write a game name in the above text box and press ENTER. The matching games from BGG will appear here:")
    bgg_game_id = None

    try:
        matching_games = search_bgg_games(game_name)
    except AttributeError as e:
        st.error(f"Error searching for games: {e}")
        matching_games = []

    selected_game = st.selectbox(":material/checklist_rtl: Select the matching game", matching_games, format_func=lambda x: x[1])
    stu.st_write("Now, select the matching game from BGG for auto detecting information like the board game image")
    if selected_game:
        bgg_game_id = selected_game[0]

    image_url, game_description, categories, mechanics, available_expansions = None, None, [], [], []
    if bgg_game_id:
        image_url, game_description, categories, mechanics, available_expansions, _ = get_bgg_game_info(bgg_game_id)
        col1, col2 = st.columns([1, 4])
        col1.image(image_url or stu.DEFAULT_IMAGE_URL, width='stretch')
        col2.caption(f"**Description**: {game_description[:300]}...")
        with col2:
            stu.st_write(f"<b>BGG URL</b>: <a href='{get_bgg_url(bgg_game_id)}'>{get_bgg_url(bgg_game_id)}</a>")
            stu.st_write(f"<b>Categories:</b> {', '.join(categories)}<br><b>Mechanics:</b> {', '.join(mechanics)}")

if st.session_state.user.is_admin:
    # Selection of the Proposition Type
    with st.container(border=True, horizontal=True, gap="xxsmall"):
        st.selectbox(
            "🤌🏻 Proposition Type",
            options=stu.get_table_proposition_types(as_list_of_dicts=True),
            key="proposition_type",
            format_func=lambda x: x["value"]
        )

events = {e["id"]: e for e in get_upcoming_events()}
with st.container(border=True, horizontal=False, gap="xxsmall"):
    use_event = st.toggle("Use an event", key="use_events_dates", value=bool(events), disabled=not events)
    if not events:
        st.warning("No upcoming events found. You can create an event in the Events page")

    # the event selector must stay outside the form: changing it must rerun the page to update date, time slots and location
    selected_event = None
    if use_event and events:
        event_id = st.selectbox("Event", options=list(events), key="selected_event_id", label_visibility="collapsed", format_func=lambda i: format_event_option(events[i]))
        selected_event = events[event_id]
    stu.st_write(
        "Selecting one of the upcoming events will automatically set the <b>date</b>, <b>location</b> and available <b>time slots</b> for this proposition.",
        color="gray"
    )

with st.form(key="create_new_proposition_form", border=True):

    # expansions selector
    expansions_to_adopt = st.multiselect(":package: Select expansions", available_expansions, key="expansions", format_func=lambda x: x['value'])

    # number of players and duration
    col1, col2 = st.columns([1, 1])
    with col1:
        st.number_input(":material/groups: Max Number of Players", min_value=1, max_value=100, step=1, key="max_players")
    with col2:
        st.number_input(f":hourglass: Duration (in minutes, step: {stu.get_duration_step()}mins)", min_value=30, max_value=24*60, step=stu.get_duration_step(), key="duration", value=60)

    # date and time
    col1, col2 = st.columns([1, 1])
    with col1:
        if selected_event:
            # the date must be one of the event days (not in the past)
            min_date = max(selected_event["start_date"], datetime.now().date())
            max_date = selected_event["end_date"]
            if not (min_date <= st.session_state.get("date", min_date) <= max_date):
                st.session_state.date = min_date  # value left from another event / free mode
            date_time = st.date_input(f":date: Date{INHERITED_FROM_LABEL}", key="date", min_value=min_date, max_value=max_date, disabled=min_date == max_date)
        else:
            # get the optional default date from the environment variable, otherwise it will be set to the current date
            default_date = datetime.strptime(os.environ.get('DEFAULT_DATE', datetime.now().strftime("%Y-%m-%d")), "%Y-%m-%d")
            date_time = st.date_input(":date: Date", value=default_date if default_date>datetime.now() else datetime.now(), key="date", min_value="today")
    with col2:
        # OLD version with granular time selection:
        # time = st.time_input("Time", step=60*30, key="time")
        # NEW version with Morning, Afternoon, Evening and Night
        time_slots = sorted(selected_event["time_slots"]) if selected_event and selected_event["time_slots"] else DEFAULT_TIME_SLOTS
        time_options_with_labels = [f"{t} - {stu.get_time_slot_label_from_time(t)}" for t in time_slots]
        # reset the time slot to the first one whenever the selected event changes (or the current one is no longer available)
        time_slots_source = selected_event["id"] if selected_event else None
        if st.session_state.get("time_slots_source") != time_slots_source or st.session_state.get("time_option") not in time_options_with_labels:
            st.session_state.time_slots_source = time_slots_source
            st.session_state.time_option = time_options_with_labels[0]
        time_option = st.selectbox(
            f":watch: Time Slot{'' if not selected_event else INHERITED_FROM_LABEL}",
            options=time_options_with_labels,
            key="time_option",
            help="Choose a time slot, you can change it in a more granular way once created, using '🖋️Edit'",
            index=0
        )
        time = stu.time_option_to_time(time_option)

    # locations
    can_users_set_location = stu.str_to_bool(os.getenv('CAN_USERS_SET_LOCATION', 'False'))
    if selected_event:
        # location forced to the event one (set in session state since the selector is disabled)
        locations = [(selected_event["location_id"], selected_event["location_alias"])]
        st.session_state.location = locations[0]
    else:
        if can_users_set_location:
            locations = stu.get_available_locations(st.session_state.user.user_id, True, False)
        else:
            locations = [list(get_default_location().values())]
        # 'id', 'street_name', 'city', 'house_number', 'country', 'alias', 'user_id'
        locations = [(loc[0], loc[5]) for loc in locations]  # id, alias
    st.selectbox(f":world_map: Location{'' if not selected_event else INHERITED_FROM_LABEL}", options=locations, key="location", format_func=lambda x: x[1], disabled=selected_event is not None)
    def_loc_alias = get_default_location()['alias']
    code_html_style = "style='color: black; background-color: #f0f0f0;font-weight: bold;'"
    stu.st_write(f"Selecting <b>{def_loc_alias}</b> as location, the table will be displayed into the "
                 f"<b>''📜{def_loc_alias}''</b> page, otherwise you'll find it into the "
                 f"<b>''🌍{stu.get_rest_of_the_world_page_name()}''</b> page")
    if not can_users_set_location:
        stu.st_write("ℹ️ User locations are not displayed at the moment. <i>(CAN_USERS_SET_LOCATION set to False)</i>")

    # notes
    st.text_area(":black_nib: Notes", key="notes")

    with st.container(border=True, gap="xxsmall"):
        st.checkbox(":material/person_add: Join me to this table once created", key="join_me_by_default", value=True)
        stu.st_write(
            "Once the table is created, <b>you'll be added to this table as a player</b>. To avoid this, disable the above option",
            color="gray"
        )

    with st.container(border=True, gap="xxsmall"):
        st.checkbox(":material/open_in_new: Bring me to this table once created", key="bring_me_to_table", value=True)
        stu.st_write(
            "Once the table is created, <b>you'll be redirected to it</b>. To avoid this, disable the above option",
            color="gray"
        )

    if st.session_state['username']:
        if bgg_game_id:
            if st.form_submit_button("Create Proposition", on_click=stu.create_callback, args=[selected_game[1] if selected_game else None, bgg_game_id, image_url]):
                st.success(f"Table proposition created successfully: {selected_game[1]} - {date_time} {time.strftime('%H:%M')}")
                if st.session_state.join_me_by_default:
                    st.success(f"You have also joined this table by default as {st.session_state.username}.")
                if st.session_state.bring_me_to_table:
                    if stu.is_default_location(st.session_state.location):
                        st.switch_page(stu.VIEW_JOIN_LOC_DEFAULT_PAGE)
                    else:
                        st.switch_page(stu.VIEW_JOIN_LOC_ROW_PAGE)
        else:
            st.form_submit_button("Create Proposition", disabled=True)
            st.warning("Select a game from the list to create a proposition.")
    else:
        st.form_submit_button("Create Proposition", disabled=True)
        if st.session_state.user.is_logged_in():
            st.warning("Set a username to create a proposition.")
        else:
            st.warning("**Log in** to create a proposition.")

stu.add_powered_by_bgg_image()

with st.sidebar:
    stu.add_donation_button()