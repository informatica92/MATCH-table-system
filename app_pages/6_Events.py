import streamlit as st
import pandas as pd
import datetime
import time
from typing import Any

import utils.streamlit_utils as stu
from utils.table_system_location import get_available_locations
from utils.table_system_location import is_default_location

MAX_DESCRIPTION_LENGTH = 1000
TIME_BEFORE_REFRESH = 3  # seconds to wait before refreshing the page after creating an event

stu.add_title_text(st, frmt="{title}")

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
                stu.get_upcoming_events.clear()  # clear the cache to force refresh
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
    if st.button("Yes, delete it"):
        stu.sql_manager.delete_event(event_to_delete['id'])
        st.success(f"Event **{event_to_delete['title']}** deleted")
        stu.get_upcoming_events.clear()  # clear the cache to force refresh
        stu.get_upcoming_events_exploded.clear()  # clear the cache to force refresh
        with st.spinner(f'Refreshing events in {TIME_BEFORE_REFRESH} seconds...'):
            time.sleep(TIME_BEFORE_REFRESH)  # small delay to ensure the event is committed
            st.rerun()

def display_event_card(event: dict|pd.Series):
    with st.container(border=True, horizontal=False, gap="xxsmall", width="content", height="stretch"):
        #       | Title
        #       | Date & Time
        # Image | Created by
        #       | Time Slots
        #       | Description
        # Edit  +  Delete
        with st.container(border=False, horizontal=True, gap="xsmall", width="content", height="stretch"):
            #       | Title
            #       | Date & Time
            # Image | Created by
            #       | Time Slots
            #       | Description
            if event['event_image_link']:
                # Image
                st.image(event['event_image_link'], width=100)
            with st.container(border=False, horizontal=False, gap="xxsmall"):
                # Title
                # Date & Time
                # Created by
                # Time Slots
                # Description
                if event['event_page_link']:
                    st.markdown(f"**(ID: {event['id']}) [{event['title']}]({event['event_page_link']})**")
                else:
                    st.write(f"**(ID: {event['id']}) {event['title']}**")
                with st.container(horizontal=True, gap="xxsmall"):
                    st.badge(f"📅 {event['start_date']}" if event['start_date'] == event['end_date'] else f"📅 {event['start_date']} → {event['end_date']}", color="blue")
                    st.badge(f"⌚ {event['start_time'].strftime('%H:%M')} - {event['end_time'].strftime('%H:%M')}", color="violet")
                st.write(f"🧒🏻 {event['created_by_username']}")
                st.write(f"🗄️ {' - '.join(event['time_slots']) if event['time_slots'] else 'No time slots specified'}")
                if event['description']:
                    st.write(event['description'])
        with st.container(border=False, horizontal=True, gap="xxsmall"):
            # Edit  +  Delete
            if st.button(":material/edit: Edit", key=f"edit_event_{event['id']}", disabled=not st.session_state.user.is_admin, width="stretch"):
                edit_event_dialog(event)
            if st.button(":material/delete: Delete", key=f"delete_event_{event['id']}", disabled=not st.session_state.user.is_admin, width="stretch"):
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

# Fetch upcoming events
events = stu.get_upcoming_events()

# Convert to DataFrame
if events:
    df = pd.DataFrame(events)
else:
    df = pd.DataFrame()

st.write(f"**Upcoming events (next {stu.DEFAULT_EVENT_UPCOMING_DAYS_AHEAD} days)**")
if df.empty:
    st.info("No upcoming events found")
else:
    # Simple calendar-like view: group by date
    # order by selector and group by selector, then sort user selection, group by user selection and display each group in an expander
    df['date'] = pd.to_datetime(df['start_date']).dt.date
    with st.container(border=False, horizontal=True, gap="xxsmall"):
        group_by = st.selectbox("Group by", options=["Location", "Date", "None"], index=0, key="events_group_by")
        order_by = st.selectbox("Order by", options=["Date", "Location"], index=0, key="events_order_by")
    stu.st_write(f"Grouping by <b>{group_by}</b> -  Ordering by <b>{order_by}</b>, << Scroll horizontally to see all events >>", size=12, color="gray")
    grouped = group_and_order_events(df, group_by, order_by)
    for key, group in grouped:
        if group_by == "Date":
            date = key[0] if isinstance(key, tuple) else key
            with st.expander(f"📅 {date.strftime('%Y-%m-%d')} ({len(group)} events)", expanded=True):
                with st.container(border=False, horizontal=True, gap="xxsmall", wrap=False):
                    for _, row in group.iterrows():
                        display_event_card(row)
        elif group_by == "Location":
            location_id, location_alias = key
            with st.expander(f"🗺️ {location_alias} ({len(group)} events)", expanded=is_default_location(location_id)):

                with st.container(border=False, horizontal=True, gap="xxsmall", wrap=False):
                    for _, row in group.iterrows():
                        display_event_card(row)
        elif group_by == "None":
            with st.container(border=False, horizontal=True, gap="xxsmall", wrap=False):
                for _, row in group.iterrows():
                    display_event_card(row)

st.markdown("---")

# Admin form to add events
if st.session_state.user.is_admin:
    st.subheader("Add Event")

    # locations available for admin: default or system locations
    locations_df = get_available_locations(None, include_system_ones=True, return_as_df=True)
    options = [ (int(r['id']), r['alias']) for _, r in locations_df.iterrows() ]
    if options:
        location = st.selectbox('Location', options=options, format_func=lambda x: f"{x[1]} (id:{x[0]})")
        location_id = location[0]
    else:
        st.warning('No available locations to create events')
        location_id = None
        st.stop()
    # title and description
    title = st.text_input('Title', value=location[1])
    description = st.text_area('Description', max_chars=MAX_DESCRIPTION_LENGTH, placeholder=f'Optional description for the event (max {MAX_DESCRIPTION_LENGTH} characters)')
    # time slots selection: default "09:00", "14:00", "18:00", "22:00" selectable among a list of all available time slots (every 15 minutes) in the 24 hours of the day
    time_slots = st.multiselect(
        'Time Slots',
        options=[f"{h:02d}:{m:02d}" for h in range(24) for m in [0, 15, 30, 45]],
        default=["09:00", "14:00", "18:00", "22:00"],
        help="Select the time slots for the event (every 15 minutes)"
    )
    with st.container(border=False, horizontal=True, gap="small"):
        # text box for link to the event page (optional)
        event_page_link = st.text_input('Event Page Link', placeholder='Optional link to the event page (e.g. Instagram, Facebook)')
        # text box for link to the event image (optional)
        event_image_link = st.text_input('Event Image Link', placeholder='Optional link to the event image')
    # start date and time (default to today and 09:00)
    with st.container(border=False, horizontal=True, gap="small"):
        start_date = st.date_input('Start Date', value=datetime.date.today(), max_value=datetime.date.today() + datetime.timedelta(days=360))
        start_time = st.time_input('Start Time', value=datetime.time(9, 0))
    # end date and time (default to today and 23:00)
    with st.container(border=False, horizontal=True, gap="small"):
        end_date = st.date_input('End Date', value=start_date)
        end_time = st.time_input('End Time', value=datetime.time(23, 0))

    send_telegram = st.checkbox('Send Telegram notification for this event', value=True)

    submit = st.button('Create Event')

    if submit:
        if not title or not start_date or not start_time or not end_date or not end_time:
            st.error('Title, start date, start time, end date, and end time are required')
        else:
            admin_user_id = st.session_state.user.user_id
            event_id = stu.sql_manager.create_event(
                title,
                description,
                start_date, start_time,
                end_date, end_time,
                location_id,
                admin_user_id,
                telegram_sent=send_telegram,
                time_slots=time_slots,
                event_page_link=event_page_link,
                event_image_link=event_image_link
            )
            st.success(f'Event created (id: {event_id})')
            if send_telegram:
                tg_out = stu.telegram_bot.send_new_event_message(
                    title=title,
                    start_date=start_date,
                    start_time=start_time.strftime('%H:%M'),
                    end_date=end_date,
                    end_time=end_time.strftime('%H:%M'),
                    created_by_username=st.session_state.user.username,
                    event_id=event_id,
                    is_default_location=False,
                    location_alias=locations_df.set_index('id').loc[location_id,'alias'] if location_id else 'Unknown',
                    description=description
                )
                if tg_out.skipped:
                    st.warning('Telegram notification skipped (no bot token or chat id configured)')
                elif tg_out.error:
                    st.error(f'Telegram error: {tg_out.error}')
                else:
                    # update the event with telegram info
                    stu.sql_manager.update_event_telegram(event_id, True, tg_out.message_id)
                    st.success('Telegram notification sent')
            # Refresh the page to show the newly created event
            stu.get_upcoming_events.clear()  # clear the cache to force refresh
            with st.spinner(f'Refreshing events in {TIME_BEFORE_REFRESH} seconds...'):
                time.sleep(TIME_BEFORE_REFRESH)  # small delay to ensure the event is committed
                st.rerun()