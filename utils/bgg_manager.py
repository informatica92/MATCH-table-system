import os
import time
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import html
import xml.etree.ElementTree as et

from streamlit import cache_data

from utils.table_system_logging import logging

BGG_API_BEARER_TOKEN = os.getenv("BGG_API_BEARER_TOKEN")
HEADERS = {"Authorization": f"Bearer {BGG_API_BEARER_TOKEN}"}


BGG_SEARCH_RETRIES = 3  # fewer retries than the default: the search is interactive (Create page)
BGG_SEARCH_TIMEOUT_SECONDS = 15


class BGGCollectionQueuedError(Exception):
    """Raised when BGG keeps returning HTTP 202 (collection request still being processed)."""
    pass


def _build_bgg_session(total_retries: int = 5) -> requests.Session:
    """Return a requests Session that retries GETs on BGG rate limiting (429) and server errors (5xx)."""
    session = requests.Session()
    retries = Retry(
        total=total_retries,  # Total number of retries
        backoff_factor=1,  # Wait time between retries (exponential backoff)
        status_forcelist=[429, 500, 502, 503, 504],  # Retry on these HTTP status codes
        allowed_methods=["GET"],  # Only retry on GET requests
        raise_on_status=False  # Do not raise on status; we'll handle it
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


@cache_data(ttl=None, max_entries=1000, persist="disk")
def get_bgg_game_info(game_id):
    logging.info(f"\tquerying BGG for {game_id}")
    # BGG API URL for game details
    url = f"https://boardgamegeek.com/xmlapi2/thing?id={game_id}"

    session = _build_bgg_session()

    try:
        # Make a GET request to fetch the game data
        response = session.get(url, headers=HEADERS)

        # Raise an HTTPError for bad responses
        response.raise_for_status()

        # Parse the XML response
        root = et.fromstring(response.content)

        # Find the game name
        game_name = root.find('item/name[@type="primary"]').get('value')

        # Find the game year published
        year = root.find('item/yearpublished')

        game_name_with_year = f"{game_name} ({year.get('value')})" if year is not None else game_name

        # Find the image tag and extract the URL
        image_url = root.find('item/image').text if root.find('item/image') is not None else None

        game_description = root.find('item/description').text or ""
        game_description = html.unescape(game_description)
        game_description = '\n'.join([s.strip() for s in game_description.splitlines()])

        categories = []
        for category in root.findall('item/link[@type="boardgamecategory"]'):
            categories.append(category.get('value'))

        mechanics = []
        for mechanic in root.findall('item/link[@type="boardgamemechanic"]'):
            mechanics.append(mechanic.get('value'))

        expansions = []
        for expansion in root.findall('item/link[@type="boardgameexpansion"]'):
            expansions.append({'id': expansion.get('id'), 'value': expansion.get('value')})

        return image_url, game_description, categories, mechanics, expansions, game_name_with_year
    except Exception as e:
        logging.error(f"Error fetching game image: {e}")
        return None, "", [], [], [], ""


def get_bgg_url(game_id):
    return f"https://boardgamegeek.com/boardgame/{game_id}"

def get_bgg_profile_page_url(username, as_html_link=False, label=None):
    url = f"https://boardgamegeek.com/user/{username}"
    if not label:
        label = url
    if as_html_link:
        return f"<a href='{url}' target='_blank'>{label}</a>"
    else:
        return url

def get_bgg_profile_collection_url(username, as_html_link=False, label=None):
    url = f"https://boardgamegeek.com/collection/user/{username}"
    if not label:
        label = url
    if as_html_link:
        return f"<a href='{url}' target='_blank'>{label}</a>"
    else:
        return url


def search_bgg_games(game_name):
    url = "https://boardgamegeek.com/xmlapi2/search"
    # params= URL-encodes the query, so names containing '&', '#', '+', ... are searched correctly
    params = {"query": game_name, "type": "boardgame"}
    try:
        session = _build_bgg_session(total_retries=BGG_SEARCH_RETRIES)
        response = session.get(url, params=params, headers=HEADERS, timeout=BGG_SEARCH_TIMEOUT_SECONDS)
        response.raise_for_status()
        root = et.fromstring(response.content)

        games = []
        for item in root.findall('item'):
            game_id = item.get('id')
            name = item.find('name').get('value')
            year = item.find('yearpublished')
            year = year.get('value') if year is not None else "Unknown Year"
            games.append((game_id, f"{name} ({year})"))

        return games
    except Exception as e:
        raise AttributeError(e)


def _to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fetch_bgg_collection(username, extra_params="", forced_subtype=None, queue_retries=10, queue_wait_seconds=10):
    """Fetch one *owned* collection query from the BGG XML API2 collection endpoint and parse it.

    ``extra_params`` is appended to the query string (e.g. "excludesubtype=boardgameexpansion").
    If ``forced_subtype`` is given, every returned game gets that subtype regardless of what BGG
    reports (see get_bgg_owned_games for why this matters).

    The collection endpoint is asynchronous: BGG may answer HTTP 202 ("your request has been queued")
    and only return the data on a subsequent call. We poll up to ``queue_retries`` times, waiting
    ``queue_wait_seconds`` between attempts.

    Raises BGGCollectionQueuedError if BGG never stops returning 202, or AttributeError on other errors.
    """
    url = f"https://boardgamegeek.com/xmlapi2/collection?username={username}&own=1&stats=1"
    if extra_params:
        url += f"&{extra_params}"

    session = _build_bgg_session()

    response = None
    for attempt in range(queue_retries):
        response = session.get(url, headers=HEADERS)
        if response.status_code == 202:
            # Request accepted but not ready yet: wait and retry.
            logging.debug(f"\tBGG collection for '{username}' queued (202), retry {attempt + 1}/{queue_retries}")
            time.sleep(queue_wait_seconds)
            continue
        break

    if response is None or response.status_code == 202:
        raise BGGCollectionQueuedError(
            f"BGG collection for '{username}' still queued after {queue_retries} retries"
        )

    try:
        response.raise_for_status()
        root = et.fromstring(response.content)
    except Exception as e:
        raise AttributeError(e)

    games = []
    for item in root.findall('item'):
        bgg_game_id = _to_int(item.get('objectid'))
        if bgg_game_id is None:
            continue

        # 'boardgame' for base games, 'boardgameexpansion' for expansions. BGG mislabels expansions
        # as 'boardgame' when no subtype filter is used, so the caller forces the correct value.
        subtype = forced_subtype if forced_subtype is not None else item.get('subtype')

        name_el = item.find('name')
        name = name_el.text if name_el is not None else None

        year_el = item.find('yearpublished')
        year_published = _to_int(year_el.text) if year_el is not None else None

        image_el = item.find('image')
        image_url = image_el.text if image_el is not None else None

        thumbnail_el = item.find('thumbnail')
        thumbnail_url = thumbnail_el.text if thumbnail_el is not None else None

        numplays_el = item.find('numplays')
        num_plays = _to_int(numplays_el.text) if numplays_el is not None else None

        min_players = max_players = playing_time = average_rating = None
        stats_el = item.find('stats')
        if stats_el is not None:
            min_players = _to_int(stats_el.get('minplayers'))
            max_players = _to_int(stats_el.get('maxplayers'))
            playing_time = _to_int(stats_el.get('playingtime'))
            average_el = stats_el.find('rating/average')
            if average_el is not None:
                average_rating = _to_float(average_el.get('value'))

        games.append({
            'bgg_game_id': bgg_game_id,
            'name': name,
            'year_published': year_published,
            'image_url': image_url,
            'thumbnail_url': thumbnail_url,
            'subtype': subtype,
            'min_players': min_players,
            'max_players': max_players,
            'playing_time': playing_time,
            'num_plays': num_plays,
            'average_rating': average_rating,
        })

    return games


def get_bgg_owned_games(username, queue_retries=10, queue_wait_seconds=10, inter_call_delay_seconds=0):
    """Fetch the games a BGG user marks as *owned*, correctly distinguishing expansions.

    BGG has a known bug: a collection query without a subtype filter (or with subtype=boardgame)
    returns both base games and expansions but reports subtype=boardgame for ALL of them, so
    expansions cannot be told apart. The documented workaround is to issue two separate queries:
      1. excludesubtype=boardgameexpansion -> only base games
      2. subtype=boardgameexpansion        -> only expansions
    We tag each result with the correct subtype ourselves and merge the two lists.

    ``inter_call_delay_seconds`` is slept between the two HTTP calls so the background sync job can
    keep every BGG request within its rate limit (see utils/bgg_collection_sync.py).

    Returns a list of dicts, one per owned game, with keys: bgg_game_id, name, year_published,
    image_url, thumbnail_url, subtype ('boardgame' or 'boardgameexpansion'), min_players,
    max_players, playing_time, num_plays, average_rating.

    Raises BGGCollectionQueuedError if BGG never stops returning 202, or AttributeError on other errors.
    """
    base_games = _fetch_bgg_collection(
        username,
        extra_params="excludesubtype=boardgameexpansion",
        forced_subtype="boardgame",
        queue_retries=queue_retries,
        queue_wait_seconds=queue_wait_seconds,
    )

    if inter_call_delay_seconds:
        time.sleep(inter_call_delay_seconds)

    expansions = _fetch_bgg_collection(
        username,
        extra_params="subtype=boardgameexpansion",
        forced_subtype="boardgameexpansion",
        queue_retries=queue_retries,
        queue_wait_seconds=queue_wait_seconds,
    )

    # Deduplicate by bgg_game_id: BGG can return the same game more than once
    #  (multiple copies, duplicate collection entries, or overlap between the two calls).
    # Keep the last occurrence so that a game returned by both calls ends up classified as an expansion
    #  (expansions are appended after the base games below).
    deduped = {}
    for game in base_games + expansions:
        deduped[game['bgg_game_id']] = game
    all_unique_games = list(deduped.values())

    return all_unique_games
