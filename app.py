"""
app.py — Sahay: AI-Powered IT Helpdesk Assistant
Main Streamlit application entry point.
"""

import uuid
import streamlit as st
from datetime import datetime

from database.db import init_db, get_all_conversations, get_conversation_stats
from services.storage import load_directory, get_employee
from services.decision_engine import process, DecisionResult

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Sahay — Intelligent IT Helpdesk",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Initialise DB on first load ───────────────────────────────────────────────
init_db()

# ── Custom CSS ────────────────────────────────────────────────────────────────
st.markdown("""
<style>
/* General */
html, body, [class*="css"] { font-family: 'Inter', sans-serif; }

/* Sidebar branding */
.sahay-brand {
    text-align: center;
    padding: 1rem 0 0.5rem;
}
.sahay-brand h1 {
    font-size: 2rem;
    font-weight: 800;
    background: linear-gradient(135deg, #6C63FF 0%, #48CAE4 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    margin: 0;
}
.sahay-brand p {
    color: #94a3b8;
    font-size: 0.8rem;
    margin: 0;
    letter-spacing: 0.08em;
    text-transform: uppercase;
}

/* Chat bubbles */
.chat-bubble-user {
    background: linear-gradient(135deg, #6C63FF, #48CAE4);
    color: white;
    padding: 0.75rem 1rem;
    border-radius: 18px 18px 4px 18px;
    margin: 0.5rem 0 0.5rem auto;
    max-width: 75%;
    word-wrap: break-word;
}
.chat-bubble-bot {
    background: #1e293b;
    color: #e2e8f0;
    padding: 0.75rem 1rem;
    border-radius: 18px 18px 18px 4px;
    margin: 0.5rem auto 0.5rem 0;
    max-width: 85%;
    word-wrap: break-word;
    border-left: 3px solid #6C63FF;
}
.chat-container {
    max-height: 480px;
    overflow-y: auto;
    padding: 1rem;
    background: #0f172a;
    border-radius: 12px;
    margin-bottom: 1rem;
}

/* Outcome badges */
.badge {
    display: inline-block;
    padding: 0.2rem 0.65rem;
    border-radius: 20px;
    font-size: 0.75rem;
    font-weight: 600;
    letter-spacing: 0.03em;
    text-transform: uppercase;
}
.badge-answered   { background: #064e3b; color: #6ee7b7; }
.badge-ticket     { background: #1e3a5f; color: #93c5fd; }
.badge-refused    { background: #450a0a; color: #fca5a5; }

.badge-high   { background: #450a0a; color: #fca5a5; }
.badge-medium { background: #422006; color: #fcd34d; }
.badge-low    { background: #064e3b; color: #6ee7b7; }

/* Metric cards */
.metric-card {
    background: #1e293b;
    border-radius: 12px;
    padding: 1.25rem;
    text-align: center;
    border: 1px solid #334155;
}
.metric-card .metric-value {
    font-size: 2.5rem;
    font-weight: 800;
    line-height: 1;
}
.metric-card .metric-label {
    color: #94a3b8;
    font-size: 0.8rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-top: 0.3rem;
}

/* Table tweaks */
.dashboard-table th { background-color: #1e293b !important; }

/* Input box */
.stTextArea textarea { border-radius: 10px !important; }
</style>
""", unsafe_allow_html=True)


# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("""
    <div class="sahay-brand">
        <h1>🛡️ Sahay</h1>
        <p>Intelligent IT Helpdesk</p>
    </div>
    """, unsafe_allow_html=True)
    st.divider()

    view = st.radio(
        "Navigation",
        ["💬  Employee Chat", "📊  Lead Dashboard"],
        label_visibility="collapsed",
    )
    st.divider()
    st.caption("Sahay v1.0 — Level 1 Core")
    st.caption("© 2026 IT Operations")


# ── Session state defaults ────────────────────────────────────────────────────
if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []
if "selected_employee" not in st.session_state:
    st.session_state.selected_employee = None


# ═══════════════════════════════════════════════════════════════════════════════
#  VIEW: EMPLOYEE CHAT
# ═══════════════════════════════════════════════════════════════════════════════
def render_chat_view():
    employees = load_directory()
    usernames = [e["username"] for e in employees]

    # Header
    col_logo, col_title = st.columns([1, 8])
    with col_logo:
        st.markdown("<div style='font-size:3rem;text-align:center;'>🛡️</div>", unsafe_allow_html=True)
    with col_title:
        st.markdown(
            "<h1 style='margin:0;padding-top:0.3rem;'>Sahay</h1>"
            "<p style='color:#94a3b8;margin:0;'>Your Intelligent IT Helpdesk Assistant</p>",
            unsafe_allow_html=True,
        )

    st.divider()

    # Employee selector
    col_emp, col_dept, col_reset = st.columns([3, 3, 1])
    with col_emp:
        selected_username = st.selectbox(
            "👤 Logged in as",
            options=usernames,
            format_func=lambda u: f"{u}",
            key="employee_selector",
        )
    employee_info = get_employee(selected_username)
    with col_dept:
        if employee_info:
            st.markdown(f"<div style='padding-top:1.9rem;color:#94a3b8;'>🏢 {employee_info.get('full_name','')} · {employee_info.get('department','')}</div>", unsafe_allow_html=True)
    with col_reset:
        st.markdown("<div style='padding-top:1.6rem;'>", unsafe_allow_html=True)
        if st.button("🗑️ Clear", help="Clear conversation history"):
            st.session_state.chat_history = []
            st.session_state.session_id = str(uuid.uuid4())
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    # Reset history if employee changes
    if st.session_state.selected_employee != selected_username:
        st.session_state.chat_history = []
        st.session_state.session_id = str(uuid.uuid4())
        st.session_state.selected_employee = selected_username

    # Chat history display
    if st.session_state.chat_history:
        chat_html = '<div class="chat-container">'
        for msg in st.session_state.chat_history:
            if msg["role"] == "user":
                chat_html += (
                    f'<div class="chat-bubble-user">'
                    f'<small style="opacity:0.7">👤 {msg["employee"]}</small><br>'
                    f'{msg["content"]}'
                    f'</div>'
                )
            else:
                outcome = msg.get("outcome", "")
                badge_class = {
                    "answered": "badge-answered",
                    "ticket_raised": "badge-ticket",
                    "refused": "badge-refused",
                }.get(outcome, "badge-answered")
                outcome_label = {
                    "answered": "✅ Answered",
                    "ticket_raised": "🎫 Ticket Raised",
                    "refused": "🚫 Refused",
                }.get(outcome, outcome)

                meta_parts = []
                if msg.get("category_label"):
                    meta_parts.append(f"📂 {msg['category_label']}")
                if msg.get("priority"):
                    p = msg["priority"]
                    p_badge = f'<span class="badge badge-{p}">{p.capitalize()}</span>'
                    meta_parts.append(f"⚡ Priority: {p_badge}")
                if msg.get("kb_article_id"):
                    meta_parts.append(f"📖 Ref: <code>{msg['kb_article_id']}</code>")
                if msg.get("ticket_id"):
                    meta_parts.append(f"🎫 Ticket: <strong>{msg['ticket_id']}</strong>")

                meta_html = " &nbsp;·&nbsp; ".join(meta_parts)

                chat_html += (
                    f'<div class="chat-bubble-bot">'
                    f'<small><span class="badge {badge_class}">{outcome_label}</span>'
                    f'&nbsp;&nbsp;{meta_html}</small><br><br>'
                    f'{msg["content"].replace(chr(10), "<br>")}'
                    f'</div>'
                )
        chat_html += '</div>'
        st.markdown(chat_html, unsafe_allow_html=True)
    else:
        st.info("👋 Hi! I'm Sahay, your IT Helpdesk Assistant. Describe your IT issue below and I'll help you resolve it.", icon="🛡️")

    # Input form
    with st.form("chat_form", clear_on_submit=True):
        user_message = st.text_area(
            "Describe your IT issue",
            placeholder="e.g. My VPN keeps disconnecting on my Mac...",
            height=100,
            label_visibility="collapsed",
        )
        col_submit, col_spacer = st.columns([1, 5])
        with col_submit:
            submitted = st.form_submit_button("Send ➤", use_container_width=True, type="primary")

    if submitted:
        raw_message = user_message.strip()
        if not raw_message:
            st.warning("Please enter a message before submitting.")
            return

        # Add user bubble to history
        st.session_state.chat_history.append({
            "role": "user",
            "employee": selected_username,
            "content": raw_message,
        })

        with st.spinner("Sahay is thinking…"):
            result: DecisionResult = process(
                employee_username=selected_username,
                message=raw_message,
                session_id=st.session_state.session_id,
            )

        # Add bot bubble to history
        st.session_state.chat_history.append({
            "role": "bot",
            "outcome": result.outcome,
            "category_label": result.category_label,
            "priority": result.priority,
            "kb_article_id": result.kb_article_id,
            "ticket_id": result.ticket_id,
            "content": result.response,
        })

        st.rerun()


# ═══════════════════════════════════════════════════════════════════════════════
#  VIEW: LEAD DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════
def render_dashboard_view():
    st.markdown(
        "<h1>📊 Helpdesk Lead Dashboard</h1>"
        "<p style='color:#94a3b8;'>Real-time visibility into all helpdesk interactions.</p>",
        unsafe_allow_html=True,
    )
    st.divider()

    stats = get_conversation_stats()

    # ── Metric cards ──────────────────────────────────────────────────────────
    c1, c2, c3, c4 = st.columns(4)
    for col, label, value, color in [
        (c1, "Total Conversations", stats["total"], "#6C63FF"),
        (c2, "Answered", stats["answered"], "#6ee7b7"),
        (c3, "Tickets Raised", stats["ticket_raised"], "#93c5fd"),
        (c4, "Refused", stats["refused"], "#fca5a5"),
    ]:
        with col:
            st.markdown(
                f'<div class="metric-card">'
                f'<div class="metric-value" style="color:{color};">{value}</div>'
                f'<div class="metric-label">{label}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )

    st.markdown("<br>", unsafe_allow_html=True)

    # ── Conversation table ────────────────────────────────────────────────────
    conversations = get_all_conversations()

    if not conversations:
        st.info("No conversations recorded yet. Have employees start chatting to populate this dashboard.", icon="💬")
        return

    # Filters
    col_f1, col_f2, col_f3 = st.columns(3)
    with col_f1:
        outcome_filter = st.selectbox("Filter by Outcome", ["All", "answered", "ticket_raised", "refused"])
    with col_f2:
        priority_filter = st.selectbox("Filter by Priority", ["All", "high", "medium", "low"])
    with col_f3:
        employee_filter = st.text_input("Filter by Employee", placeholder="e.g. rahul.m")

    filtered = conversations
    if outcome_filter != "All":
        filtered = [c for c in filtered if c["outcome"] == outcome_filter]
    if priority_filter != "All":
        filtered = [c for c in filtered if c.get("priority") == priority_filter]
    if employee_filter.strip():
        filtered = [c for c in filtered if employee_filter.strip().lower() in c["employee"].lower()]

    st.markdown(f"**Showing {len(filtered)} of {len(conversations)} records**")
    st.divider()

    # ── Conversation detail cards ─────────────────────────────────────────────
    for conv in filtered:
        outcome = conv["outcome"]
        badge_map = {
            "answered":     ("✅ Answered",      "#064e3b", "#6ee7b7"),
            "ticket_raised": ("🎫 Ticket Raised", "#1e3a5f", "#93c5fd"),
            "refused":      ("🚫 Refused",        "#450a0a", "#fca5a5"),
        }
        label, bg, fg = badge_map.get(outcome, ("Unknown", "#334155", "#e2e8f0"))

        priority = conv.get("priority") or "—"
        p_color = {"high": "#fca5a5", "medium": "#fcd34d", "low": "#6ee7b7"}.get(priority, "#e2e8f0")

        created_raw = conv.get("created_at", "")
        try:
            created_dt = datetime.fromisoformat(created_raw)
            created_str = created_dt.strftime("%d %b %Y, %H:%M")
        except Exception:
            created_str = created_raw

        with st.expander(
            f"[{conv['employee']}] — {conv['message'][:80]}{'…' if len(conv['message']) > 80 else ''}  |  {label}",
            expanded=False,
        ):
            col_a, col_b, col_c = st.columns(3)
            with col_a:
                st.markdown(f"**Employee:** `{conv['employee']}`")
                st.markdown(f"**Department:** {conv.get('department') or '—'}")
                st.markdown(f"**Timestamp:** {created_str}")
            with col_b:
                st.markdown(f"**Category:** {conv.get('category') or '—'}")
                st.markdown(
                    f"**Priority:** <span style='color:{p_color};font-weight:600;'>{priority.capitalize()}</span>",
                    unsafe_allow_html=True,
                )
                st.markdown(
                    f"**Outcome:** <span style='background:{bg};color:{fg};padding:2px 10px;border-radius:12px;font-size:0.8rem;font-weight:600;'>{label}</span>",
                    unsafe_allow_html=True,
                )
            with col_c:
                st.markdown(f"**KB Article:** `{conv.get('kb_article') or '—'}`")
                st.markdown(f"**Ticket ID:** `{conv.get('ticket_id') or '—'}`")

            st.markdown("---")
            st.markdown(f"**Employee Message:**\n> {conv['message']}")
            st.markdown(f"**Decision Explanation:**\n> {conv.get('explanation') or '—'}")

            with st.expander("View full response", expanded=False):
                st.markdown(conv.get("response") or "—")


# ── Route ─────────────────────────────────────────────────────────────────────
if view == "💬  Employee Chat":
    render_chat_view()
else:
    render_dashboard_view()
