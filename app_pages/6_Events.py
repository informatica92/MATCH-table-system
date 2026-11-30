import streamlit as st
import pandas as pd
import datetime
import time

import utils.streamlit_utils as stu
from utils.table_system_location import get_available_locations, is_default_location
from utils.table_system_event import (get_upcoming_events, get_upcoming_events_exploded, display_event_card,
                                      group_and_order_events, MAX_DESCRIPTION_LENGTH, TIME_BEFORE_REFRESH,
                                      DEFAULT_EVENT_UPCOMING_DAYS_AHEAD)


stu.add_title_text(st, frmt="{title}")

# Fetch upcoming events
events_df: pd.DataFrame = get_upcoming_events(as_df=True)    # type: ignore[bad-assignment]

st.write(f"**Upcoming events (next {DEFAULT_EVENT_UPCOMING_DAYS_AHEAD} days)**")
if events_df.empty:
    st.info("No upcoming events found")
else:
    # Simple calendar-like view: group by date
    # order by selector and group by selector, then sort user selection, group by user selection and display each group in an expander
    events_df['date'] = pd.to_datetime(events_df['start_date']).dt.date
    with st.container(border=False, horizontal=True, gap="xxsmall"):
        group_by = st.selectbox("Group by", options=["Location", "Date", "None"], index=0, key="events_group_by")
        order_by = st.selectbox("Order by", options=["Date", "Location"], index=0, key="events_order_by")
    stu.st_write(f"Grouping by <b>{group_by}</b> -  Ordering by <b>{order_by}</b>, << Scroll horizontally to see all events >>", size=12, color="gray")
    grouped = group_and_order_events(events_df, group_by, order_by)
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
            get_upcoming_events.clear()  # clear the cache to force refresh
            get_upcoming_events_exploded.clear()
            with st.spinner(f'Refreshing events in {TIME_BEFORE_REFRESH} seconds...'):
                time.sleep(TIME_BEFORE_REFRESH)  # small delay to ensure the event is committed
                st.rerun()