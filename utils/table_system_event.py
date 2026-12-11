import streamlit as st
import pandas as pd
import datetime
import time
from typing import Any

from utils.sql_manager import SQLManager
from utils.table_system_proposition import StreamlitTablePropositions, TableProposition, JoinedPlayerOrProposer

sql_manager = SQLManager()

import utils.streamlit_utils as stu
from utils.table_system_location import get_available_locations, is_default_location

MAX_DESCRIPTION_LENGTH = 1000
TIME_BEFORE_REFRESH = 3  # seconds to wait before refreshing the page after creating an event
DEFAULT_EVENT_UPCOMING_DAYS_AHEAD = 360  # days ahead to fetch upcoming events
INHERITED_FROM_LABEL = " (inherited from event)"


@st.cache_data(ttl=60 * 60)  # cache for 1 hour
def get_upcoming_events(as_df: bool = False) -> list[dict] | pd.DataFrame:
    """Return a list of upcoming events (dicts) from the database, optionally exploding multi-day events."""
    return sql_manager.get_upcoming_events(days_ahead=DEFAULT_EVENT_UPCOMING_DAYS_AHEAD, explode_days=False, as_df=as_df)


@st.cache_data(ttl=60 * 60)  # cache for 1 hour
def get_upcoming_events_exploded(as_df: bool = False) -> list[dict] | pd.DataFrame:
    """Return a list of upcoming events (dicts) from the database, exploding multi-day events into individual days."""
    return sql_manager.get_upcoming_events(days_ahead=DEFAULT_EVENT_UPCOMING_DAYS_AHEAD, explode_days=True, as_df=as_df)


def format_event_option(event_to_format: dict) -> str:
    """Label of an event in a selector: '<title> (<dates>) @ <location alias>'."""
    if event_to_format["start_date"] == event_to_format["end_date"]:
        dates = f"{event_to_format['start_date']}"
    else:
        dates = f"{event_to_format['start_date']} → {event_to_format['end_date']}"
    return f"{event_to_format['title']} ({dates}) @ {event_to_format.get('location_alias') or 'Unknown'}"


def clear_events_cache_and_refresh_tables(reason: str, **kwargs):
    """Clear the events cache and refresh the table propositions: tables linked to an event show event data (e.g. location)."""
    get_upcoming_events.clear()
    get_upcoming_events_exploded.clear()
    StreamlitTablePropositions.refresh_table_propositions(reason, **kwargs)


@st.dialog(title=f"Edit Event")
def edit_event_dialog(event_to_edit: dict|pd.Series):
    with st.form(key=f"edit_event_form_{event_to_edit['id']}"):
        # title and description
        event_new_title = st.text_input('Title', value=event_to_edit['title'])
        event_new_description = st.text_area('Description', max_chars=MAX_DESCRIPTION_LENGTH, value=event_to_edit['description'] or '', placeholder=f'Optional description for the event (max {MAX_DESCRIPTION_LENGTH} characters)')
        # time slots
        event_new_time_slots = st.multiselect(
            'Time Slots',
            options=[f"{h:02d}:{m:02d}" for h in range(24) for m in [0, 15, 30, 45]],
            default=event_to_edit['time_slots'] if event_to_edit['time_slots'] else ["09:00", "14:00", "18:00", "22:00"],
            help="Select the time slots for the event (every 15 minutes)"
        )
        # location
        event_new_location_format_func = lambda x: f"{x[1]} (id:{x[0]})"
        event_new_location_options = [ (int(r['id']), r['alias']) for _, r in get_available_locations(None, include_system_ones=True, return_as_df=True).iterrows() ]
        event_new_location_index = [i for i, (loc_id, _) in enumerate(event_new_location_options) if loc_id == event_to_edit['location_id']][0] if event_to_edit['location_id'] else 0
        event_new_location_id = st.selectbox(
            'Location',
            options=event_new_location_options,
            format_func=event_new_location_format_func,
            index=event_new_location_index
        )
        # start date and time
        with st.container(border=False, horizontal=True, gap="xxsmall"):
            event_new_start_date = st.date_input('Start Date', value=event_to_edit['start_date'], max_value=datetime.date.today() + datetime.timedelta(days=360))
            event_new_start_time = st.time_input('Start Time', value=event_to_edit['start_time'])
        # end date and time
        with st.container(border=False, horizontal=True, gap="xxsmall"):
            event_new_end_date = st.date_input('End Date', value=event_to_edit['end_date'], max_value=datetime.date.today() + datetime.timedelta(days=360))
            event_new_end_time = st.time_input('End Time', value=event_to_edit['end_time'])
        with st.container(border=False, horizontal=True, gap="xxsmall"):
            event_new_page_link = st.text_input('Event Page Link', value=event_to_edit['event_page_link'] or '', placeholder='Optional link to the event page (e.g. Instagram, Facebook)')
            event_new_image_link = st.text_input('Event Image Link', value=event_to_edit['event_image_link'] or '', placeholder='Optional link to the event image')
        event_update_submit = st.form_submit_button('Update Event')
        if event_update_submit:
            if not event_new_title or not event_new_start_date or not event_new_start_time or not event_new_end_date or not event_new_end_time:
                st.error('Title, start date, start time, end date, and end time are required')
            else:
                stu.sql_manager.update_event(
                    event_id=event_to_edit['id'],
                    title=event_new_title,
                    description=event_new_description,
                    start_date=event_new_start_date,
                    start_time=event_new_start_time,
                    end_date=event_new_end_date,
                    end_time=event_new_end_time,
                    event_page_link=event_new_page_link,
                    event_image_link=event_new_image_link,
                    location_id=event_new_location_id[0],
                    time_slots=event_new_time_slots
                )
                st.success(f'Event updated (id: {event_to_edit["id"]})')
                clear_events_cache_and_refresh_tables("Event Update", event_id=event_to_edit['id'])  # clear the cache to force refresh
                with st.spinner(f'Refreshing events in {TIME_BEFORE_REFRESH} seconds...'):
                    stu.telegram_bot.send_update_event_message(
                        old_title=event_to_edit['title'],
                        new_title=event_new_title,
                        old_start_date=event_to_edit['start_date'],
                        new_start_date=event_new_start_date,
                        old_start_time=event_to_edit['start_time'].strftime('%H:%M'),
                        new_start_time=event_new_start_time.strftime('%H:%M'),
                        old_end_date=event_to_edit['end_date'],
                        new_end_date=event_new_end_date,
                        old_end_time=event_to_edit['end_time'].strftime('%H:%M'),
                        new_end_time=event_new_end_time.strftime('%H:%M'),
                        old_location_alias=event_to_edit['location_alias'],
                        new_location_alias=event_new_location_id[1],
                        old_description=event_to_edit['description'],
                        new_description=event_new_description,
                        created_by_username=event_to_edit['created_by_username'],
                        event_id=event_to_edit['id'],
                        is_default_location=is_default_location(event_to_edit['location_id']),
                        image_url=event_new_image_link
                    )
                    time.sleep(TIME_BEFORE_REFRESH)  # small delay to ensure the event is committed
                    st.rerun()

@st.dialog(title=f"Delete Event")
def delete_event_dialog(event_to_delete: dict|pd.Series):
    st.warning(f"Are you sure you want to delete the event **{event_to_delete['title']}**?")
    linked_tables = stu.sql_manager.count_event_table_propositions(event_to_delete['id'])
    if linked_tables:
        st.info(f"**{linked_tables}** table(s) are linked to this event: they will be unlinked and will keep the "
                f"event location (**{event_to_delete['location_alias'] or 'Unknown'}**), date and time.")
    if st.button("Yes, delete it"):
        stu.sql_manager.delete_event(event_to_delete['id'])
        st.success(f"Event **{event_to_delete['title']}** deleted")
        clear_events_cache_and_refresh_tables("Event Delete", event_id=event_to_delete['id'])  # clear the cache to force refresh
        with st.spinner(f'Refreshing events in {TIME_BEFORE_REFRESH} seconds...'):
            time.sleep(TIME_BEFORE_REFRESH)  # small delay to ensure the event is committed
            st.rerun()

def display_event_card(event: dict|pd.Series):
    with st.container(border=True, horizontal=False, gap="xxsmall", width="content", height="stretch"):
        # Title
        #       | Date & Time
        # Image | Created by
        #       | Time Slots
        # Description
        # Edit  +  Delete

        # Title
        with st.container(horizontal=True, horizontal_alignment="center", width="stretch", border=False):
            if event['event_page_link']:
                st.markdown(f"**(ID: {event['id']}) [{event['title']}]({event['event_page_link']})**")
            else:
                st.write(f"**(ID: {event['id']}) {event['title']}**")
        st.space(size="xxsmall")  # spacer
        with st.container(border=False, horizontal=True, gap="small", width="content", height="stretch", wrap=False):
            #       | Date & Time
            # Image | Created by
            #       | Time Slots
            if event['event_image_link']:
                # Image
                st.image(event['event_image_link'], width=100)
            with st.container(border=False, horizontal=False, gap="xxsmall"):
                # Date & Time
                # Created by
                # Time Slots
                # Description
                st.badge(f"📅 {event['start_date']}" if event['start_date'] == event['end_date'] else f"📅 {event['start_date']} → {event['end_date']}", color="blue")
                st.badge(f"⌚ {event['start_time'].strftime('%H:%M')} - {event['end_time'].strftime('%H:%M')}", color="violet")
                # st.write(f"🧒🏻 {event['created_by_username']}")
                user = JoinedPlayerOrProposer(
                    user_id=event['created_by_user_id'],
                    username=event['created_by_username'],
                    email=event['created_by_email']
                )
                stu.create_user_info(user=user, table_id=event['id'], icon="🧔🏻", popover=True)
                # st.write(f"🗄️ {' - '.join(event['time_slots']) if event['time_slots'] else 'No time slots specified'}")
                with st.popover("🗄️ Time Slots", width="stretch"):
                    st.write(f"{' - '.join(event['time_slots']) if event['time_slots'] else 'No time slots specified'}")
                # with st.container(horizontal=True, gap="xxsmall", wrap=False):
                #     st.write("🗄️")
                #     st.write("<br>".join(event['time_slots']) if event['time_slots'] else 'No time slots specified', unsafe_allow_html=True)
        # Description
        if event['description']:
            with st.popover(f"📒 **Notes**: {event['description'][:20]}...", width="stretch"):
                st.write(event['description'])
        st.space(size="xxsmall")  # spacer to push buttons to the right
        with st.container(border=False, horizontal=True, gap="xxsmall", wrap=False):
            # Edit  +  Delete
            if st.button(":material/edit: Edit", key=f"edit_event_{event['id']}", disabled=not st.session_state.user.is_admin, width="stretch"):
                edit_event_dialog(event)
            if st.button(":material/delete: Delete", key=f"delete_event_{event['id']}", disabled=not st.session_state.user.is_admin, width="stretch", type="primary"):
                delete_event_dialog(event)

def group_and_order_events(events_df: pd.DataFrame, group_by: str, order_by: str) -> list[tuple[Any, pd.DataFrame]]:
    if group_by == "Date":
        grouped = events_df.groupby(['start_date'])
    elif group_by == "Location":
        grouped = events_df.groupby(['location_id', 'location_alias'])
    else:
        grouped = [(None, events_df)]

    grouped_and_ordered_events = []
    for key, group in grouped:
        if order_by == "Date":
            group = group.sort_values(by=['start_date', 'start_time', 'location_alias'])
        elif order_by == "Location":
            group = group.sort_values(by=['location_id', 'location_alias', 'start_date', 'start_time'])
        grouped_and_ordered_events.append((key, group))
    return grouped_and_ordered_events

def get_edit_event_options_for_table_proposition(table_proposition: TableProposition) -> dict[int, dict]:
    """Events selectable in the Edit dialog: the upcoming ones plus the currently linked one (even if no longer upcoming)."""
    events = {e["id"]: e for e in get_upcoming_events()}
    old_event = table_proposition.event
    if old_event and old_event.event_id not in events:
        # e.g. an event already ended while its table is still visible (tables are hidden 1 day after their date)
        events[old_event.event_id] = {
            "id": old_event.event_id,
            "title": old_event.event_title,
            "start_date": old_event.event_start_date,
            "end_date": old_event.event_end_date,
            "location_id": table_proposition.location_id,
            "location_alias": table_proposition.location.location_alias,
            "time_slots": [],
        }
    return events
