import streamlit as st

import os
import datetime

import utils.streamlit_utils as stu
from utils.bgg_manager import get_bgg_url
from utils.altair_manager import timeline_chart
from utils.table_system_proposition import TableProposition, TablePropositionExpansion, StreamlitTablePropositions
from utils.table_system_overlaps import check_overlaps_in_joined_tables, render_overlaps_table_buttons
from utils.table_system_location import get_default_location
from utils.table_system_event import get_edit_event_options_for_table_proposition, format_event_option, INHERITED_FROM_LABEL

from st_show_more import st_show_more


@st.dialog("🖋️ Edit Table")
def dialog_edit_table_proposition(old_table_proposition: TableProposition):
    table_id = old_table_proposition.table_id
    old_event = old_table_proposition.event
    today = datetime.date.today()

    # EVENT: outside the form since changing it must rerun the dialog to update the date range and the location
    events = get_edit_event_options_for_table_proposition(old_table_proposition)
    with st.container(border=True, gap="xxsmall"):
        use_event = st.toggle("🎪 Linked to an event", value=old_event is not None, disabled=not events, key=f"edit_use_event_{table_id}")
        selected_event = None
        if use_event and events:
            event_ids = list(events)
            event_index = event_ids.index(old_event.event_id) if old_event else 0
            selected_event_id = st.selectbox(
                "Event", options=event_ids, index=event_index, key=f"edit_event_{table_id}",
                label_visibility="collapsed", format_func=lambda i: format_event_option(events[i])
            )
            selected_event = events[selected_event_id]
        stu.st_write(
            "When linked to an event, the table <b>location</b> is inherited from the event and the <b>date</b> must be "
            "one of the event days. Disable the toggle to unlink the event and choose the location manually.",
            color="gray"
        )

    with st.form(key=f"form-edit-{table_id}"):
        with st.container(gap=stu.SPACE_BETWEEN_VERTICAL_COMPONENTS):
            col1, col2 = st.columns([1, 1])
            with col1:
                game_name = st.text_input("Game Name", value=old_table_proposition.game_name, disabled=True)
                max_players = st.number_input("Max Players", value=old_table_proposition.max_players, step=1, min_value=old_table_proposition.joined_count)
                if selected_event:
                    # the date must be one of the event days (not in the past, unless it's already the table date)
                    max_date = selected_event["end_date"]
                    min_date = min(max(selected_event["start_date"], min(old_table_proposition.date, today)), max_date)
                    default_date = min(max(old_table_proposition.date, min_date), max_date)
                    # the key depends on the event, so the widget is re-created (with a valid value) when the event changes
                    date = st.date_input(
                        f"Date{INHERITED_FROM_LABEL}", value=default_date, min_value=min_date, max_value=max_date,
                        disabled=min_date == max_date, key=f"edit_date_{table_id}_{selected_event['id']}"
                    )
                else:
                    date = st.date_input("Date", value=old_table_proposition.date, min_value=min(old_table_proposition.date, today), key=f"edit_date_{table_id}")
            with col2:
                bgg_game_id = st.text_input("BGG Game ID", value=old_table_proposition.bgg_game_id, help=stu.BGG_GAME_ID_HELP, disabled=True)
                duration = st.number_input(f"Duration (minutes, step: {stu.get_duration_step()}mins)", value=old_table_proposition.duration, step=stu.get_duration_step())
                time = st.time_input(
                    "Time", value=old_table_proposition.time, step=60*30,
                    help=f"Event time slots: {', '.join(sorted(selected_event['time_slots']))}" if selected_event and selected_event.get("time_slots") else None
                )

            # locations
            if selected_event:
                # location inherited from the event (not editable, not saved into the table)
                location_options = [(selected_event["location_id"], selected_event["location_alias"] or "Unknown")]
                location = st.selectbox(
                    f"Location{INHERITED_FROM_LABEL}", options=location_options, format_func=lambda x: x[1],
                    disabled=True, key=f"location_edit_{table_id}_{selected_event['id']}"
                )
            else:
                locations = stu.get_available_locations(st.session_state.user.user_id, True, False)  # 'id', 'street_name', 'city', 'house_number', 'country', 'alias', 'user_id'
                locations = [(loc[0], loc[5]) for loc in locations]
                # default: the current (effective) location, i.e. the event one if the table is being unlinked from it
                location_old_index = None
                for i, (loc_id, alias) in enumerate(locations):
                    if loc_id == old_table_proposition.location_id:
                        location_old_index = i
                        break
                    if location_old_index is None and alias == old_table_proposition.location.location_alias:
                        location_old_index = i
                location = st.selectbox("Location", options=locations, index=location_old_index, key=f"location_edit_{table_id}", format_func=lambda x: x[1])

            # expansions
            expansions_options = TablePropositionExpansion.to_list_of_dicts(old_table_proposition.available_expansions)
            expansions_default = TablePropositionExpansion.to_list_of_dicts(old_table_proposition.expansions)
            st.multiselect("Expansions", options=expansions_options, default=expansions_default, format_func=lambda x: x['value'], key="expansions_edit")

            # notes
            notes = st.text_area("Notes", value=old_table_proposition.notes)

            # table proposition type
            propositions_types = stu.get_table_proposition_types(as_list_of_dicts=True)
            # in case the old proposition type is not in the list, we set it to 0 (default => Proposition) that is always present
            index = old_table_proposition.proposition_type_id if old_table_proposition.proposition_type_id in [pt['id'] for pt in propositions_types] else 0
            if st.session_state.user.is_admin:
                st.selectbox("Proposition Type", options=propositions_types, key="proposition_type_edit", format_func=lambda x: x["value"], index=index)
            else:
                st.session_state['proposition_type_edit'] = propositions_types[index]

            submitted = st.form_submit_button("💾 Update", width="stretch")
            if submitted:
                if not selected_event and not location:
                    st.error("Select a location (or link the table to an event).")
                else:
                    stu.update_table_propositions(
                        old_table_proposition,
                        game_name,
                        max_players,
                        date,
                        time,
                        duration,
                        notes,
                        bgg_game_id,
                        location[0] if location else None,  # effective location (event one if linked), saved only if not linked
                        st.session_state.expansions_edit,
                        st.session_state.proposition_type_edit['id'],
                        event_id=selected_event["id"] if selected_event else None,
                        location_alias=location[1] if location else None,
                        event_title=selected_event["title"] if selected_event else None
                    )
                    st.rerun()

@st.dialog("⛔ Delete Proposition")
def dialog_delete_table_proposition(table_proposition: TableProposition):
    with st.form(key=f"form-delete-{table_proposition.table_id}"):
        st.write(f"Please, confirm you want to delete Table {table_proposition.table_id}:")
        st.write(f"**{table_proposition.game_name}**")

        if table_proposition.joined_count:
            joined_players_markdown = '\n\t - '  + '\n\t - '.join(player.username for player in table_proposition.seated_players)
            waitlist_markdown = ""
            if table_proposition.waitlist_count:
                waitlist_markdown = (f"- with {table_proposition.waitlist_count} player(s) in waitlist: "
                                     + '\n\t - ' + '\n\t - '.join(player.username for player in table_proposition.waitlist_players) + "\n ")
            st.write(f"Details:\n "
                     f"- proposed by **{table_proposition.proposed_by.username}**\n "
                     f"- with {table_proposition.joined_count} player(s): {joined_players_markdown}\n "
                     f"{waitlist_markdown}")
        else:
            st.write(f"Details:\n "
                     f"- proposed by **{table_proposition.proposed_by.username}**\n "
                     f"- without any joined player\n ")
        st.write("")
        submitted = st.form_submit_button("⛔ Yes, delete table and its joined player(s)")
        if submitted:
            stu.delete_callback(table_proposition.table_id)
            st.rerun()

def display_joined_player(section_name, table_proposition: TableProposition, joined_player_obj, in_waitlist=False):
    """Show a joined player (user info expander + leave button). Waitlist players get a gray background (see WAITLIST_PLAYER_CSS)."""
    if joined_player_obj.username is None:
        return
    key_prefix = stu.WAITLIST_PLAYER_KEY_PREFIX if in_waitlist else "joined_player_"
    container_key = f"{key_prefix}{table_proposition.table_id}_{joined_player_obj.user_id}_{section_name}"
    with st.container(horizontal=True, vertical_alignment="center", key=container_key):  # NEW in Streamlit 1.48.0
        stu.create_user_info(user=joined_player_obj, table_id=table_proposition.table_id)
        # LEAVE
        st.button(
            "Leave",
            key=f"leave_{table_proposition.table_id}_{joined_player_obj.username}_{section_name}",
            on_click=stu.leave_callback, args=[table_proposition.table_id, joined_player_obj.username, joined_player_obj.user_id],
            disabled=not stu.can_current_user_leave(joined_player_obj.username, table_proposition.proposed_by.username),
            help="Only the table owner or the player himself can leave a table.",
            icon="⛔"
        )

def display_table_proposition(section_name, table_proposition: TableProposition):
    # Check if the BGG game ID is valid and set the BGG URL
    if table_proposition.bgg_game_id and int(table_proposition.bgg_game_id) >= 1:
        bgg_url = get_bgg_url(table_proposition.bgg_game_id)
        st.subheader(f"Table {table_proposition.table_id}: [{table_proposition.game_name}]({bgg_url})", anchor=f"table-{table_proposition.table_id}")
    else:
        st.subheader(f"Table {table_proposition.table_id}: {table_proposition.game_name}", anchor=f"table-{table_proposition.table_id}")

    # Create three columns
    col1, col2, col3 = st.columns([2, 3, 3])

    with col1:  # image, description, categories, mechanics
        with st.container(horizontal=False, gap="xxsmall"):
            st.image(table_proposition.image_url or stu.DEFAULT_IMAGE_URL)
            st_show_more(table_proposition.game_description, preview=120, size=12, color="gray", more_label="more", less_label="less")
            st_show_more(table_proposition.categories, prefix="**Categories:** ", preview=2, size=12, color="gray", more_label="more", less_label="less")
            st_show_more(table_proposition.mechanics, prefix="**Mechanics:** ", preview=2, size=12, color="gray", more_label="more", less_label="less")

    with col2:  # time, date, duration, proposed by, location, expansions, notes
        with st.container(horizontal=False, gap=stu.SPACE_BETWEEN_VERTICAL_COMPONENTS):
            with st.container(horizontal=True):
                st.badge(f"**{table_proposition.time.strftime('%H:%M')}**", icon="⌚", color="violet")
                st.badge(f"{table_proposition.date}", icon="📅", color="blue")
                st.badge(stu.format_duration_in_h_min(table_proposition.duration, suffix="h"), icon="⏳", color="orange")
            stu.create_user_info(user=table_proposition.proposed_by, table_id=table_proposition.table_id, icon="🧔🏻", label=" **Proposed by** ")
            if table_proposition.event:
                with st.expander(f"🎪 **Event**: {table_proposition.event.event_title}"):
                    st.write(f"📅 {table_proposition.event.get_dates_label()}")
                    st.page_link(stu.EVENTS_PAGE, label="See all the events", icon="🔗")
            location_from_event_label = " *(from event)*" if table_proposition.event else ""
            with st.expander(f"🗺️ **Location**: {table_proposition.location.location_alias}{location_from_event_label}"):
                location_markdown = table_proposition.location.to_markdown(st.session_state.user, icon="🔗")
                # location_markdown includes address + link to google maps IF default location or logged users
                # otherwise it is equal to "*Unknown*"
                st.write(location_markdown)
            with st.expander(f"📦 **Expansions** ({len(table_proposition.expansions)}):"):
                expansions_markdown = TablePropositionExpansion.to_markdown_list(table_proposition.expansions)
                st.write(expansions_markdown)
            with st.expander(f"📒 **Notes**: {table_proposition.get_notes_preview()}"):
                st.write(table_proposition.notes)

    with col3:  # players joined (seated) + waitlist
        with st.container(horizontal=False, gap=stu.SPACE_BETWEEN_VERTICAL_COMPONENTS):
            is_full = table_proposition.is_full
            st.write(f":{'red' if is_full else 'green'}[**Joined Players ({table_proposition.joined_count}/{table_proposition.max_players}):**]")
            for joined_player_obj in table_proposition.seated_players:
                display_joined_player(section_name, table_proposition, joined_player_obj)
            # WAITLIST: players joined after the table was full, shown only if any (collapsed by default)
            if table_proposition.waitlist_count:
                with st.expander(f"⏳ **Waitlist** ({table_proposition.waitlist_count})", expanded=False):
                    stu.st_write("ℹ️ Players who joined after the table was full", color="gray", size=12)
                    with st.container(horizontal=False, gap=stu.SPACE_BETWEEN_VERTICAL_COMPONENTS):
                        for joined_player_obj in table_proposition.waitlist_players:
                            display_joined_player(section_name, table_proposition, joined_player_obj, in_waitlist=True)

    # Create four columns for action buttons
    with st.container(horizontal=True, vertical_alignment="center"):
        # JOIN (or join the waitlist, if the table is full)
        if st.session_state['username']:
            current_user_id = st.session_state.user.user_id
            if table_proposition.is_in_waitlist(current_user_id):
                join_label = f"⏳ *In waitlist (#{table_proposition.get_waitlist_position(current_user_id)})*"
            elif table_proposition.joined(current_user_id):
                join_label = "✅ *Already joined*"
            elif is_full:
                join_label = f"⏳ Join Table {table_proposition.table_id} waitlist"
            else:
                join_label = f"✅ Join Table {table_proposition.table_id}"
            st.button(
                join_label,
                key=f"join_{table_proposition.table_id}_{section_name}",
                width='stretch',
                disabled=table_proposition.joined(current_user_id),
                help=f"Table {table_proposition.table_id} is full: you will be added to the waitlist and you will automatically "
                     f"take the place of the first seated player that leaves the table." if is_full else None,
                on_click=stu.join_callback, args=[table_proposition.table_id, st.session_state['username'], current_user_id]
            )
        else:
            if st.session_state.user.is_logged_in():
                st.warning("Set a username to join a table.")
            else:
                st.warning("**Log in** to join a table.")
        # DELETE
        if st.button(
            "⛔ Delete",
            key=f"delete_{table_proposition.table_id}_{section_name}",
            width='stretch',
            disabled=not stu.can_current_user_delete_and_edit(table_proposition.proposed_by.username),
            help="Only the table owner can delete their tables."
        ):
            dialog_delete_table_proposition(table_proposition)
        # EDIT
        if st.button(
            "🖋️ Edit",
            key=f"edit_{table_proposition.table_id}_{section_name}",
            width='stretch',
            disabled=not stu.can_current_user_delete_and_edit(table_proposition.proposed_by.username),
            help="Only the table owner can edit their tables."
        ):
            dialog_edit_table_proposition(table_proposition)
        # FAKE SPACE ON THE RIGHT
        st.space("stretch")

def view_table_propositions():
    for proposition in st.session_state.propositions:
        proposition: TableProposition
        display_table_proposition(section_name="list", table_proposition=proposition)

def timeline_table_propositions():
    df = st.session_state.propositions.to_df(
        username=st.session_state.user.username,
        add_group=True, add_status=True, add_start_and_end_date=True
    )

    chart = timeline_chart(df)
    selected_data = st.altair_chart(chart, width='stretch', on_select="rerun", theme=None)

    st.subheader("Selected item")

    if selected_data:
        if selected_data.get("selection", {}).get("param_1", {}) and len(selected_data["selection"]["param_1"]) != 0:
            _id = selected_data["selection"]["param_1"][0]['table_id']
            selected_row = df[df['table_id'] == _id].iloc[0]
            display_table_proposition(section_name="timeline", table_proposition=TableProposition.from_dict(selected_row))
        else:
            st.info("Select an item above to see details here")
    else:
        st.info("Select an item above to see details here")

def dataframe_table_propositions():

    df = st.session_state.propositions.to_df(
        username=st.session_state.user.username,
        add_bgg_url=True, add_players_fraction=True, add_joined=True
    )

    column_config = {
        "table_id":  st.column_config.TextColumn("ID", width="small"),
        "image_url": st.column_config.ImageColumn("Image", width="small"),
        "bgg":  st.column_config.LinkColumn("BGG", display_text="link"),
        "date":  st.column_config.DateColumn("Date"),
        "time": st.column_config.TimeColumn("Time", format='HH:mm'),
        "duration": st.column_config.NumberColumn("Duration", format="%dmin", width="small"),
        "players": st.column_config.TextColumn("Players"),
        "seated_players": st.column_config.ListColumn("Joined Players"),
        "waitlist_players": st.column_config.ListColumn("Waitlist"),
        "game_name": st.column_config.TextColumn("Name"),
        "proposed_by_username": st.column_config.TextColumn("Proposed By"),
        "joined": st.column_config.CheckboxColumn("Joined", width="small"),
        "location_alias": st.column_config.TextColumn("Location"),
        "event_title": st.column_config.TextColumn("Event"),
    }
    # 'table_id', 'image', 'time', 'game_name', 'duration', 'date', 'players', 'joined_players', 'proposed_by_username', 'joined', 'bgg'
    columns_order =  ['table_id', 'image_url', 'date', 'time', 'game_name', 'duration', 'players', 'proposed_by_username', 'joined', 'location_alias', 'event_title', 'bgg', 'seated_players', 'waitlist_players']
    selected_data = st.dataframe(df, hide_index=True, width='stretch', column_config=column_config, column_order=columns_order, on_select="rerun", selection_mode="single-row", row_height=50)

    st.subheader("Selected item")

    if selected_data:
        if selected_data.get("selection", {}).get("rows", {}) and len(selected_data["selection"]["rows"]) != 0:
            _id = selected_data["selection"]["rows"][0]
            selected_row = df.iloc[_id]
            display_table_proposition(section_name="timeline", table_proposition=TableProposition.from_dict(selected_row))
        else:
            st.info("Select an item above to see details here")
    else:
        st.info("Select an item above to see details here")

def create_view_and_join_page():

    # gray background for the players in the waitlist (see display_joined_player)
    st.html(stu.WAITLIST_PLAYER_CSS)

    # redirect to "User" page if username is not set
    stu.redirect_to_user_page_if_username_not_set()

    # title and help button
    stu.add_title_text(st, frmt="{title}")

    # print(f"Location mode [View Page]: {st.session_state.location_mode}")

    # additional sidebar widgets
    with st.sidebar:
        with st.container(border=True):
            st.selectbox("View mode", options=["📜List", "📊Timeline", "◻️Table"], key="view_mode")
        stu.add_donation_button()

    # refresh and filter buttons
    with st.container(horizontal=True, gap="xsmall", wrap=False):
        # REFRESH
        refresh_button = st.button("🔄️ Refresh", key="refresh", width='stretch')
        if refresh_button:
            StreamlitTablePropositions.refresh_table_propositions("Refresh")
        # FILTERS
        filter_label_num_active_filters = stu.get_num_active_filters(as_str=True)
        with st.popover(f"🔍 {filter_label_num_active_filters}Filters", width='stretch'):
            st.toggle(
                "Joined by me",
                key="joined_by_me",
                value=False,
                on_change=StreamlitTablePropositions.refresh_table_propositions, kwargs={"reason": "Filtering joined_by_me"},
                disabled=not st.session_state['username']
            )
            st.toggle(
                "Proposed by me",
                key="proposed_by_me",
                value=False,
                on_change=StreamlitTablePropositions.refresh_table_propositions, kwargs={"reason": "Filtering proposed_by_me"},
                disabled=not st.session_state['username']
            )
            location_options = {'default': get_default_location()['alias'], 'row': stu.get_rest_of_the_world_page_name()}
            location_filter_disabled = st.session_state.location_mode is not None
            st.pills(
                "Locations",
                options=location_options.keys(),
                default=st.session_state.location_mode,
                format_func=lambda x: location_options[x],
                key="location_mode_filter",
                disabled=location_filter_disabled,
                help="You can't use this filter in this page" if location_filter_disabled else "Select a location to filter tables by location.",
                on_change=StreamlitTablePropositions.refresh_table_propositions, kwargs={"reason": "Filtering Location"}
            )
            proposition_options = stu.get_table_proposition_types(as_reversed_dict=True)
            proposition_filter_disabled = st.session_state.proposition_type_id_mode is not None
            st.pills(
                "Proposition Types",
                options=proposition_options.keys(),
                default=st.session_state.proposition_type_id_mode,
                format_func=lambda x: proposition_options[x],
                key="proposition_type_id_mode_filter",
                disabled=st.session_state.proposition_type_id_mode is not None,
                help="You can't use this filter in this page" if proposition_filter_disabled else "Select a proposition type to filter tables by type.",
                on_change=StreamlitTablePropositions.refresh_table_propositions, kwargs={"reason": "Filtering Proposition Type"}
            )
        # OVERLAPS
        errors, warnings = check_overlaps_in_joined_tables(st.session_state.global_propositions)
        num_overlaps = len(errors) + len(warnings)
        if num_overlaps == 0:
            with st.popover("✅ No overlaps", width='stretch'):
                st.write("No overlaps found")
        else:
            with st.popover(f"{':exclamation:' if len(errors) else ':warning:'} {num_overlaps} overlaps", width='stretch'):
                if len(errors):
                    st.write(f":exclamation: {len(errors)} important:")
                    for error_left, error_right in errors:
                        st.write(f"Table **\"{error_left.game_name}\"** (ID {error_left.table_id}) :red[has the same start date] "
                                 f"time as **\"{error_right.game_name}\"** (ID {error_right.table_id})")
                        render_overlaps_table_buttons(error_left, error_right, "err")
                if len(warnings):
                    st.write(f":warning: {len(warnings)} warnings:")
                    for warning_left, warning_right in warnings:
                        st.write(f"Table **\"{warning_left.game_name}\"** (ID {warning_left.table_id}) :orange[has a partial "
                                 f"overlap] with **\"{warning_right.game_name}\"** (ID {warning_right.table_id})")
                        render_overlaps_table_buttons(warning_left, warning_right, "warn")
        # FAKE SPACE ON THE RIGHT
        st.space("stretch")

    # statistics with st.metrics
    with st.container(horizontal=True, gap="xxsmall"):
        st.metric(
            "Tables",
            f"{len(st.session_state.propositions)} :material/table_restaurant:",
            border=False,
            help="The total number of available tables."
        )
        st.metric(
            "Proposed by me",
            f"{len(st.session_state.propositions.get_proposed_tables())} :material/add_box:",
            border=False,
            help="The total number of tables proposed by me."
        )
        st.metric(
            "Joined by me",
            f"{len(st.session_state.propositions.get_joined_tables())} :material/how_to_reg:",
            border=False,
            help="The number of tables **joined by me**, together with the **resulting play time in hh:mm** (see below)",
            delta=f"{stu.format_duration_in_h_min(st.session_state.propositions.get_booked_play_time())}h",
            delta_arrow="off",
            delta_color="gray"
        )
        st.metric(
            "Players",
            f"{st.session_state.propositions.get_distinct_num_players()} :material/groups:",
            border=False,
            help="The total number of distinct players that have joined the available tables."
        )
        # st.metric(
        #     "Play Time",
        #     f"{stu.format_duration_in_h_min(st.session_state.propositions.get_booked_play_time())}h",
        #     border=False,
        #     help="The total expected play time booked by the joined tables of the current user."
        # )

    # show propositions
    if len(st.session_state.propositions) == 0:
        st.info("No table propositions available, use the \"**➕Create**\" page to create a new one."
                "\n\n*NB: tables are automatically hidden after 1 day*")
        with st.container(horizontal=True, gap="xsmall", horizontal_alignment="center", vertical_alignment="center"):
            st.write("What can you do? Visit the following pages:")
            st.page_link(st.Page(stu.CREATE_PAGE, icon="➕"))
            st.page_link(st.Page(stu.EVENTS_PAGE, icon="📅", title="Events", url_path="events"))
            if stu.str_to_bool(os.getenv('BGG_COLLECTION_SYNC_ENABLED')):
                st.page_link(st.Page(stu.OWNED_GAMES_PAGE, icon="🎲", title="Owned Games", url_path="ownedgames"))
    else:
        if st.session_state['view_mode'] == "📜List":
            view_table_propositions()
        elif st.session_state['view_mode'] == "📊Timeline":
            timeline_table_propositions()
        else:
            dataframe_table_propositions()

    st.divider()
    stu.add_powered_by_bgg_image()

    if st.session_state.get("last_created_table_id"):
        navigate_to_table_id = st.session_state.last_created_table_id
        stu.scroll_to(f"table-{navigate_to_table_id}")
        st.session_state.last_created_table_id = None