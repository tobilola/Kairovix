import logging
from datetime import datetime
import pandas as pd
import psycopg
import streamlit as st
from streamlit_calendar import calendar
from settings import EQUIPMENT_LIST, INCUCYTE_SLOTS, SLOTS, lab_today, parse_time, normalize_email
from database import init_db, get_user, available_slots, add_booking, list_bookings, delete_booking
from accounts import authenticate, request_code, redeem_code, email_enabled

st.set_page_config(page_title='Kairovix – Lab Scheduler', layout='centered')
st.title('🔬 Kairovix: Smart Lab Equipment Scheduler')
st.markdown('Book time slots for lab equipment in real time.')
log = logging.getLogger(__name__)

@st.cache_resource
def prepare():
    init_db()
    return True

try:
    prepare()
except Exception:
    log.exception('Database initialization failed')
    st.error('Database unavailable. Please contact the administrator.')
    st.stop()

if 'user_email' not in st.session_state:
    st.session_state.user_email = None

try:
    user = get_user(st.session_state.user_email) if st.session_state.user_email else None
except Exception:
    log.exception('Account lookup failed'); st.error('Database unavailable.'); st.stop()
if user and (user['disabled'] or not user['active'] or user['session_version'] != st.session_state.get('session_version')):
    user = None
if not user:
    st.session_state.user_email = None

if user:
    st.success(f"Logged in as {user['email']} ({user['lab']})")
    with st.expander('Profile / Lab'):
        st.write(f"Your Lab: **{user['lab']}**")
        st.caption('Contact your administrator to correct your lab assignment.')
    if st.button('Logout'):
        st.session_state.clear(); st.rerun()
else:
    st.warning('Log in or activate your account to book equipment.')
    login_email = st.text_input('Email')
    login_password = st.text_input('Password', type='password')
    if st.button('Sign In'):
        try:
            email = normalize_email(login_email)
            version = authenticate(email, login_password)
            if version:
                st.session_state.user_email = email
                st.session_state.session_version = version
                st.rerun()
            else:
                st.error('Invalid credentials, inactive account or too many attempts.')
        except ValueError as e:
            st.error(str(e))
        except Exception:
            log.exception('Login failed'); st.error('Unable to sign in. Please try again.')
    with st.expander('Create Account / Forgot Password / Activate', expanded=False):
        if email_enabled():
            col1, col2 = st.columns(2)
            for col, label, signup in [(col1,'Create Account',True),(col2,'Forgot Password',False)]:
                if col.button(label):
                    try:
                        request_code(login_email, signup=signup)
                        st.success('If eligible, a one-time code has been sent to your email.')
                    except ValueError as e:
                        st.error(str(e))
                    except Exception:
                        log.exception('Email delivery failed'); st.error('Could not send email. Contact your administrator.')
        else:
            st.info('Ask your administrator for a private activation or reset code. Email delivery is not configured.')
        with st.form('activate'):
            activation_email = st.text_input('Account email', value=login_email)
            code = st.text_input('One-time code', type='password')
            password = st.text_input('New password (at least 12 characters)', type='password')
            confirm = st.text_input('Confirm new password', type='password')
            if st.form_submit_button('Activate / Reset password'):
                try:
                    if password != confirm:
                        st.error('Passwords do not match.')
                    elif redeem_code(activation_email, code, password):
                        st.success('Password saved. Sign in above.')
                    else:
                        st.error('Invalid or expired code, or too many attempts.')
                except ValueError as e:
                    st.error(str(e))
                except Exception:
                    log.exception('Activation failed'); st.error('Could not activate account.')

if user:
    with st.expander('📅 Book Equipment', expanded=True):
        # Date/equipment selectors are intentionally outside the submit form so that
        # availability updates immediately on selection changes.
        equipment = st.selectbox('Select Equipment', EQUIPMENT_LIST)
        name = st.text_input('Your Name')
        st.text_input('Your Lab', value=user['lab'], disabled=True)
        start_date = st.date_input('Start Date', value=lab_today())
        start_time_str = st.text_input('Start Time (12hr)', placeholder='e.g. 09:00 AM')
        end_date = st.date_input('End Date', value=lab_today())
        end_time_str = st.text_input('End Time (12hr)', placeholder='e.g. 02:30 PM')
        start = end = None
        try:
            start, end = parse_time(start_date,start_time_str), parse_time(end_date,end_time_str)
        except ValueError:
            pass
        valid = bool(start and end and start < end)
        available = []
        if valid:
            try:
                available = available_slots(equipment,start,end)
            except Exception:
                log.exception('Availability query failed'); st.error('Could not load availability.')
        else:
            st.info('Enter valid start and end dates/times to see availability.')
        slot = ''
        if equipment in SLOTS:
            st.markdown('**IncuCyte Tray — availability**' if equipment == 'IncuCyte' else '**Fume Hood — choose a hood**')
            groups = INCUCYTE_SLOTS if equipment == 'IncuCyte' else [SLOTS[equipment]]
            for group in groups:
                for col, choice in zip(st.columns(2),group):
                    status = '🟢 Available' if choice in available else ('🔒 Booked' if valid else '—')
                    col.markdown(f'**{choice}** — {status}')
            slot = st.radio('Choose an available slot', available, index=None, key=f'slot_{equipment}') if available else None
        elif valid and not available:
            st.warning('Equipment is not available for this period.')
        if st.button('✅ Submit Booking', disabled=not(valid and available and slot is not None)):
            try:
                add_booking(user,name,equipment,slot,start,end)
                st.success(f'✅ Booking confirmed for **{equipment}**')
            except psycopg.errors.ExclusionViolation:
                st.error('This equipment or slot was just booked during the selected period. Choose another time.')
            except ValueError as e:
                st.error(str(e))
            except Exception:
                log.exception('Booking failed'); st.error('Booking could not be saved. Please try again.')

    def frame(rows):
        return pd.DataFrame([{'DocID': r['id'], 'User': r['name'], 'Email': r['email'], 'Lab': r['lab'], 'Equipment': r['equipment'], 'Slot': r['slot'],
             'Start Date': r['starts_at'].strftime('%Y-%m-%d'), 'Start Time': r['starts_at'].strftime('%I:%M %p'),
             'End Date': r['ends_at'].strftime('%Y-%m-%d'), 'End Time': r['ends_at'].strftime('%I:%M %p'),
             'Start Hour': r['starts_at'].strftime('%H')} for r in rows])

    with st.expander('📋 Upcoming Bookings', expanded=False):
        all_labs = st.checkbox('Show all labs', value=True) if user['role']=='admin' else False
        filter_equipment = st.selectbox('Filter by Equipment', ['All']+EQUIPMENT_LIST)
        filter_date = st.date_input('Choose date', value=lab_today()) if st.checkbox('Filter by a specific date') else None
        try:
            rows = list_bookings(user, filter_equipment, filter_date, all_labs)
            if rows:
                st.table(frame(rows)[['User','Lab','Equipment','Slot','Start Date','Start Time','End Date','End Time']].rename(columns={'User':'Name'}))
            else:
                st.info('No bookings match your filters.')
        except Exception:
            log.exception('Booking list failed'); st.error('Could not load bookings.')

    with st.expander('📅 Equipment-Specific Calendar', expanded=False):
        eq = st.selectbox('Select Equipment to View', EQUIPMENT_LIST)
        try:
            rows = list_bookings(user,eq,all_labs=True)
            events = [{'id':r['id'], 'title': f"{r['equipment']} ({r['name']})" + (f" – {r['slot']}" if r['slot'] else ''),
                       'start':r['starts_at'].isoformat(), 'end':r['ends_at'].isoformat(), 'allDay':False,
                       'backgroundColor':'#1E90FF','borderColor':'#1E90FF'} for r in rows]
            if events:
                calendar(events, options={'initialView':'dayGridMonth','height':'600px'}, key='equipment_calendar')
            else:
                st.info('No bookings yet.')
        except Exception:
            log.exception('Calendar failed'); st.error('Could not load calendar.')

    if user['role'] == 'admin':
        with st.expander('📊 Analytics Dashboard (Admin)', expanded=False):
            try:
                rows = list_bookings(user,all_labs=True)
                df = frame(rows)
                if df.empty:
                    st.info('No bookings yet.')
                else:
                    selected_lab = st.selectbox('Filter by Lab',['All']+sorted(df['Lab'].unique()))
                    if selected_lab != 'All':
                        df = df[df['Lab']==selected_lab].copy()
                    st.download_button('⬇️ Download Bookings (filtered CSV)',df.drop(columns=['Start Hour']).to_csv(index=False),'bookings_filtered.csv','text/csv')
                    st.metric('Total Bookings',len(df))
                    st.markdown('### Most Used Equipment (Chart)')
                    st.bar_chart(df['Equipment'].value_counts().rename('Bookings'))
                    st.markdown('### Peak Booking Hours (Chart)')
                    st.bar_chart(df['Start Hour'].value_counts().sort_index().rename('Bookings'))
                    st.markdown('### Equipment Usage Details')
                    detail_eq = st.selectbox('Equipment details',['—']+sorted(df['Equipment'].unique()))
                    if detail_eq != '—':
                        details = df[df['Equipment']==detail_eq]
                        for record in details.to_dict('records'):
                            c1,c2,c3 = st.columns([3,3,1])
                            c1.write(f"{record['User']} — {record['Lab']}")
                            c2.write(f"{record['Start Date']} {record['Start Time']} → {record['End Date']} {record['End Time']} ({record['Slot'] or '—'})")
                            if c3.button('Delete',key='del_'+record['DocID']):
                                st.session_state.pending_delete = record['DocID']
                        pending = st.session_state.get('pending_delete')
                        if pending and pending in details['DocID'].values:
                            st.warning('Confirm permanent deletion of the selected booking.')
                            if st.button('Confirm deletion'):
                                if delete_booking(user,pending):
                                    st.session_state.pop('pending_delete',None); st.rerun()
                            if st.button('Cancel deletion'):
                                st.session_state.pop('pending_delete',None); st.rerun()
                        if detail_eq in SLOTS:
                            st.markdown('##### Slot / Hood Usage')
                            st.bar_chart(details['Slot'].value_counts().rename('Bookings'))
            except Exception:
                log.exception('Analytics failed'); st.error('Could not load analytics.')
    else:
        st.info('🔒 Analytics is restricted to admin users.')
else:
    st.info('🔒 You must log in to access bookings and analytics.')

st.markdown('---')
st.markdown("<div style='text-align:center; opacity:0.8;'>Powered by <b>TOBI HealthOps AI</b></div>",unsafe_allow_html=True)
