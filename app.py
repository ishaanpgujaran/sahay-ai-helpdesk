"""
app.py — Sahay: AI-Powered IT Helpdesk Assistant
Main Streamlit application entry point (Level 3: Evaluation, Human Override & Audit Trail).
"""

import uuid
import streamlit as st
from datetime import datetime

# Load .env if present
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from database.db import (
    init_db,
    get_all_conversations,
    get_conversation_by_id,
    apply_override,
    get_audit_logs,
    get_conversation_stats,
)
from services.storage import load_directory, get_employee, load_categories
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
.badge-answered    { background: #064e3b; color: #6ee7b7; }
.badge-ticket      { background: #1e3a5f; color: #93c5fd; }
.badge-refused     { background: #450a0a; color: #fca5a5; }
.badge-overridden  { background: #7c2d12; color: #fdba74; border: 1px solid #ea580c; }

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

/* Override review box */
.review-panel {
    background: #0f172a;
    border: 1px solid #334155;
    border-radius: 12px;
    padding: 1.25rem;
    margin-bottom: 1rem;
}

/* Audit entry card */
.audit-card {
    background: #1e293b;
    border-radius: 10px;
    padding: 1rem 1.25rem;
    border: 1px solid #334155;
    margin-bottom: 0.75rem;
}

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
    st.caption("Sahay v3.0 — Level 3 Audit & Human Override")
    st.caption("Actor Mode: **Helpdesk Lead**")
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
            st.markdown(
                f"<div style='padding-top:1.9rem;color:#94a3b8;'>🏢 {employee_info.get('full_name','')} · {employee_info.get('department','')}</div>",
                unsafe_allow_html=True,
            )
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

        st.session_state.chat_history.append({
            "role": "user",
            "employee": selected_username,
            "content": raw_message,
        })

        with st.spinner("Sahay is processing…"):
            result: DecisionResult = process(
                employee_username=selected_username,
                message=raw_message,
                session_id=st.session_state.session_id,
            )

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
#  VIEW: LEAD DASHBOARD (Level 3: Review, Human Override & Audit Trail)
# ═══════════════════════════════════════════════════════════════════════════════
def render_dashboard_view():
    st.markdown(
        "<h1>📊 Helpdesk Lead Dashboard</h1>"
        "<p style='color:#94a3b8;'>Real-time operational visibility, human-in-the-loop overrides, and append-only audit trail.</p>",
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

    conversations = get_all_conversations()
    if not conversations:
        st.info("No conversations recorded yet. Have employees start chatting to populate this dashboard.", icon="💬")
        return

    # Tabs for Level 3 navigation
    tab_log, tab_override, tab_audit = st.tabs([
        "📋  Conversation Log",
        "✏️  Human Decision Override",
        "📜  Audit History & Trail",
    ])

    # ─────────────────────────────────────────────────────────────────────────
    # TAB 1: CONVERSATION LOG
    # ─────────────────────────────────────────────────────────────────────────
    with tab_log:
        col_f1, col_f2, col_f3 = st.columns(3)
        with col_f1:
            outcome_filter = st.selectbox("Filter by Outcome", ["All", "answered", "ticket_raised", "refused"], key="log_outcome_filter")
        with col_f2:
            priority_filter = st.selectbox("Filter by Priority", ["All", "high", "medium", "low"], key="log_priority_filter")
        with col_f3:
            employee_filter = st.text_input("Filter by Employee", placeholder="e.g. rahul.m", key="log_emp_filter")

        filtered = conversations
        if outcome_filter != "All":
            filtered = [c for c in filtered if c["outcome"] == outcome_filter]
        if priority_filter != "All":
            filtered = [c for c in filtered if c.get("priority") == priority_filter]
        if employee_filter.strip():
            filtered = [c for c in filtered if employee_filter.strip().lower() in c["employee"].lower()]

        st.markdown(f"**Showing {len(filtered)} of {len(conversations)} records**")
        st.divider()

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

            is_overridden = bool(conv.get("is_overridden"))
            override_tag = " <span class='badge badge-overridden'>⚠️ Overridden</span>" if is_overridden else ""

            created_raw = conv.get("created_at", "")
            try:
                created_dt = datetime.fromisoformat(created_raw)
                created_str = created_dt.strftime("%d %b %Y, %H:%M")
            except Exception:
                created_str = created_raw

            header_text = f"#{conv['id']} [{conv['employee']}] — {conv['message'][:70]}{'…' if len(conv['message']) > 70 else ''}  |  {label}"
            if is_overridden:
                header_text += " [OVERRIDDEN]"

            with st.expander(header_text, expanded=False):
                col_a, col_b, col_c = st.columns(3)
                with col_a:
                    st.markdown(f"**Conversation ID:** `#{conv['id']}`")
                    st.markdown(f"**Employee:** `{conv['employee']}`")
                    st.markdown(f"**Department:** {conv.get('department') or '—'}")
                    st.markdown(f"**Timestamp:** {created_str}")
                with col_b:
                    st.markdown(f"**Current Category:** `{conv.get('category') or '—'}`")
                    st.markdown(
                        f"**Current Priority:** <span style='color:{p_color};font-weight:600;'>{priority.capitalize()}</span>",
                        unsafe_allow_html=True,
                    )
                    st.markdown(
                        f"**Current Outcome:** <span style='background:{bg};color:{fg};padding:2px 10px;border-radius:12px;font-size:0.8rem;font-weight:600;'>{label}</span>{override_tag}",
                        unsafe_allow_html=True,
                    )
                with col_c:
                    st.markdown(f"**KB Article:** `{conv.get('kb_article') or '—'}`")
                    st.markdown(f"**Ticket ID:** `{conv.get('ticket_id') or '—'}`")

                if is_overridden:
                    st.info(
                        f"✏️ **Human Override Active:** Originally classified by AI as "
                        f"`{conv.get('original_category') or 'None'}` (Priority: `{conv.get('original_priority') or '—'}`, Outcome: `{conv.get('original_outcome') or '—'}`).\n\n"
                        f"Overridden by **{conv.get('overridden_by') or 'Lead'}** at {conv.get('overridden_at', '')}.\n"
                        f"**Reason:** *\"{conv.get('override_reason') or 'No reason recorded.'}\"*",
                        icon="🛡️",
                    )

                st.markdown("---")
                st.markdown(f"**Employee Message (Sanitized):**\n> {conv['message']}")
                st.markdown(f"**AI Decision Explanation:**\n> {conv.get('explanation') or '—'}")

                with st.expander("View full employee response", expanded=False):
                    st.markdown(conv.get("response") or "—")

    # ─────────────────────────────────────────────────────────────────────────
    # TAB 2: HUMAN DECISION OVERRIDE (Level 3)
    # ─────────────────────────────────────────────────────────────────────────
    with tab_override:
        st.markdown("### ✏️ Review & Override AI Decision")
        st.markdown(
            "A helpdesk lead may review any conversation and correct the AI's classification, priority, or outcome. "
            "Every change is tracked in an immutable, append-only audit trail."
        )

        conv_options = [c["id"] for c in conversations]
        conv_lookup = {c["id"]: c for c in conversations}

        def _format_conv(cid):
            c = conv_lookup[cid]
            status_flag = " [OVERRIDDEN]" if c.get("is_overridden") else ""
            return f"#{c['id']} — [{c['employee']}] {c['message'][:55]}… (Outcome: {c['outcome']}){status_flag}"

        selected_cid = st.selectbox(
            "Select Conversation to Review & Override",
            options=conv_options,
            format_func=_format_conv,
            key="override_conv_selector",
        )

        target_conv = get_conversation_by_id(selected_cid)
        if target_conv:
            st.markdown("<div class='review-panel'>", unsafe_allow_html=True)
            col_r1, col_r2 = st.columns(2)
            with col_r1:
                st.markdown(f"**Conversation ID:** `#{target_conv['id']}`")
                st.markdown(f"**Employee:** `{target_conv['employee']}` ({target_conv.get('department','')})")
                st.markdown(f"**Employee Message:**\n> *\"{target_conv['message']}\"*")
            with col_r2:
                st.markdown(
                    f"**Original AI Decision:**\n"
                    f"- Category: `{target_conv.get('original_category') or target_conv.get('category') or 'None'}`\n"
                    f"- Priority: `{target_conv.get('original_priority') or target_conv.get('priority') or '—'}`\n"
                    f"- Outcome: `{target_conv.get('original_outcome') or target_conv.get('outcome')}`"
                )
                if target_conv.get("is_overridden"):
                    st.warning(
                        f"Current decision is already human-overridden by **{target_conv.get('overridden_by')}**.\n"
                        f"Reason: *\"{target_conv.get('override_reason')}\"*",
                        icon="⚠️",
                    )
            st.markdown("</div>", unsafe_allow_html=True)

            # Categories list
            all_cats = load_categories()
            cat_ids = [c["id"] for c in all_cats]
            cat_label_map = {c["id"]: c["label"] for c in all_cats}

            current_cat = target_conv.get("category") or "other"
            current_pri = target_conv.get("priority") or "medium"
            current_out = target_conv.get("outcome") or "answered"

            cat_index = cat_ids.index(current_cat) if current_cat in cat_ids else len(cat_ids) - 1
            pri_options = ["high", "medium", "low"]
            pri_index = pri_options.index(current_pri) if current_pri in pri_options else 1
            out_options = ["answered", "ticket_raised", "refused"]
            out_index = out_options.index(current_out) if current_out in out_options else 0

            with st.form("override_form"):
                st.markdown("#### Modify Decision Fields")
                col_m1, col_m2, col_m3 = st.columns(3)
                with col_m1:
                    new_category = st.selectbox(
                        "Category",
                        options=cat_ids,
                        index=cat_index,
                        format_func=lambda cid: cat_label_map.get(cid, cid),
                    )
                with col_m2:
                    new_priority = st.selectbox(
                        "Priority",
                        options=pri_options,
                        index=pri_index,
                        format_func=lambda p: p.capitalize(),
                    )
                with col_m3:
                    new_outcome = st.selectbox(
                        "Outcome",
                        options=out_options,
                        index=out_index,
                        format_func=lambda o: {
                            "answered": "✅ Answered",
                            "ticket_raised": "🎫 Ticket Raised",
                            "refused": "🚫 Refused",
                        }.get(o, o),
                    )

                override_reason = st.text_area(
                    "Override Reason (Required)",
                    placeholder="Explain why this AI decision is being modified (e.g. AI misclassified VPN issue as Other; escalating to High priority).",
                    help="A detailed justification is required for the audit trail.",
                )

                col_sub, col_actor = st.columns([2, 4])
                with col_sub:
                    submitted_override = st.form_submit_button("💾 Save Human Override", type="primary", use_container_width=True)
                with col_actor:
                    st.caption("Acting Lead Identity: **Helpdesk Lead** (authenticated internal role)")

            if submitted_override:
                if not override_reason or not override_reason.strip():
                    st.error("❌ A non-empty reason is mandatory before applying an override.")
                else:
                    try:
                        res = apply_override(
                            conversation_id=target_conv["id"],
                            new_category=new_category,
                            new_priority=new_priority,
                            new_outcome=new_outcome,
                            reason=override_reason,
                            actor="Helpdesk Lead",
                        )
                        st.success(
                            f"✅ Decision for Conversation #{target_conv['id']} overridden successfully!\n\n"
                            f"**Changes applied:** {len(res['changes'])} field(s) updated in the append-only audit trail.\n\n"
                            f"**Effective Decision:** Category: `{res['effective']['category']}` | "
                            f"Priority: `{res['effective']['priority'].capitalize()}` | "
                            f"Outcome: `{res['effective']['outcome']}`"
                        )
                        st.rerun()
                    except ValueError as err:
                        st.warning(f"⚠️ {err}")

    # ─────────────────────────────────────────────────────────────────────────
    # TAB 3: AUDIT HISTORY & TRAIL (Level 3)
    # ─────────────────────────────────────────────────────────────────────────
    with tab_audit:
        st.markdown("### 📜 Append-Only Audit Trail")
        st.markdown(
            "Every human override is recorded as an immutable log entry. "
            "Entries track the previous value, new value, justification, acting lead, and timestamp."
        )

        col_a1, col_a2 = st.columns(2)
        with col_a1:
            audit_emp_filter = st.text_input("Filter Audit Logs by Employee", placeholder="e.g. amit.s", key="audit_emp_filter")
        with col_a2:
            audit_conv_filter = st.text_input("Filter by Conversation ID", placeholder="e.g. 1", key="audit_cid_filter")

        cid_param = None
        if audit_conv_filter.strip():
            try:
                cid_param = int(audit_conv_filter.strip().replace("#", ""))
            except ValueError:
                pass

        logs = get_audit_logs(
            conversation_id=cid_param,
            employee=audit_emp_filter.strip() if audit_emp_filter.strip() else None,
        )

        if not logs:
            st.info("No audit log records found matching the filter criteria.", icon="ℹ️")
        else:
            st.markdown(f"**Total Audit Records:** `{len(logs)}`")
            for log in logs:
                dt_str = log["created_at"]
                try:
                    dt = datetime.fromisoformat(log["created_at"])
                    dt_str = dt.strftime("%d %b %Y, %H:%M:%S")
                except Exception:
                    pass

                field_name = log["field_name"].capitalize()
                old_v = log["old_value"] or "—"
                new_v = log["new_value"] or "—"

                st.markdown(f"""
                <div class="audit-card">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.4rem;">
                        <strong>Log #{log['id']} · Conversation #{log['conversation_id']}</strong>
                        <span style="color:#94a3b8; font-size:0.8rem;">🕒 {dt_str}</span>
                    </div>
                    <div>👤 <strong>Employee:</strong> <code>{log['employee']}</code> ({log.get('department','')}) &nbsp;·&nbsp; 
                         🛡️ <strong>Actor:</strong> <span style="color:#6ee7b7; font-weight:600;">{log['actor']}</span></div>
                    <div style="margin: 0.4rem 0;">
                        📝 <strong>Field Changed:</strong> <code>{field_name}</code> &nbsp;
                        <span style="color:#fca5a5; text-decoration:line-through;">{old_v}</span>
                        &nbsp;➔&nbsp;
                        <span style="color:#6ee7b7; font-weight:600;">{new_v}</span>
                    </div>
                    <div style="color:#cbd5e1; font-size:0.85rem; margin-top:0.3rem;">
                        💬 <strong>Reason:</strong> <em>"{log['reason']}"</em>
                    </div>
                    <div style="color:#64748b; font-size:0.75rem; margin-top:0.4rem;">
                        Original Message: "{log['message'][:90]}{'…' if len(log['message']) > 90 else ''}"
                    </div>
                </div>
                """, unsafe_allow_html=True)


# ── Route ─────────────────────────────────────────────────────────────────────
if view == "💬  Employee Chat":
    render_chat_view()
else:
    render_dashboard_view()
