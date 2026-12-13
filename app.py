from datetime import datetime, timezone
from functools import partial
from pathlib import Path

import pandas as pd
import streamlit as st

from assistant_chat import (
    DESTINATIONS, PAGES, ModelUnavailable, answer_question,
    build_facts, load_knowledge, offline_guide,
)
from hosted_chat import DEFAULT_DAILY_LIMIT, MODEL, hosted_answer


ROOT = Path(__file__).resolve().parent
FLOW = {"rules": "Κανόνες", "qwen3:8b": "Qwen3-8B"}
ACTION = {
    "draft": "Νέο προσχέδιο",
    "monitor": "Παρακολούθηση",
    "update": "Ενημέρωση αιτήματος",
    "human_review": "Παραπομπή σε άνθρωπο",
    "error": "Χωρίς αποδεκτή απόφαση",
}
TELEMETRY = {"complete": "Πλήρης", "stale": "Παρωχημένη", "missing": "Ελλιπής"}
SIGNAL = {"persistent": "Επίμονη", "transient": "Παροδική"}
TOOLS = {
    "get_telemetry": "Ανάκτηση τηλεμετρίας",
    "refresh_telemetry": "Ανανέωση τηλεμετρίας",
    "get_same_incident_ticket": "Έλεγχος υπάρχοντος αιτήματος",
}
SOURCES = {
    "cases": "data/incident_cases.csv",
    "results": "data/benchmark_results.csv",
    "routing": "data/benchmark_summary.csv",
    "prediction": "data/test_metrics.csv",
    "scores": "data/demo_scores.csv",
    "demo_actions": "data/demo_actions.csv",
    "telemetry": "data/d009_telemetry.csv",
}
DEMO = "D009"


st.set_page_config(page_title="Κέντρο ειδοποιήσεων αστοχιών ψύξης", page_icon="❄️", layout="wide")


@st.cache_data(show_spinner=False)
def read_csv(path, modified_ns):
    return pd.read_csv(path, encoding="utf-8-sig")


def load_sources():
    paths = {name: ROOT / path for name, path in SOURCES.items()}
    missing = [SOURCES[name] for name, path in paths.items() if not path.is_file()]
    if missing:
        st.error("Λείπουν τα αρχεία δεδομένων της επίδειξης.")
        st.write(missing)
        st.caption("Διατηρήστε τον φάκελο data στο ίδιον φάκελο με την εφαρμογή.")
        st.stop()
    try:
        return {name: read_csv(path, path.stat().st_mtime_ns) for name, path in paths.items()}
    except (OSError, UnicodeError, pd.errors.ParserError, pd.errors.EmptyDataError) as error:
        st.error(f"Δεν ήταν δυνατή η ανάγνωση των δεδομένων: {error}")
        st.stop()


def decimal(value, digits=2):
    return f"{value:.{digits}f}".replace(".", ",")


def jump(case_id):
    st.session_state["screen"] = "Καρτέλα περιστατικού"
    st.session_state["case_id"] = case_id


def open_simulator():
    st.session_state["screen"] = "Προσομοιωτής Κανόνα Θερμοκρασίας"


def landing(data):
    with st.container(border=True):
        show_assistant(data)
    st.subheader("Γρήγορη πρόσβαση")
    d009, e1, simulation = st.columns(3)
    d009.button("D009 · Έγκριση προσχεδίου", width="stretch", on_click=jump, args=(DEMO,))
    e1.button("E1 · Απόρριψη πρότασης", width="stretch", on_click=jump, args=("E1",))
    simulation.button("Άνοιγμα προσομοιωτή", width="stretch", on_click=open_simulator)


def follow_help_route(key):
    title, case_id, _ = DESTINATIONS[key]
    if case_id is not None:
        jump(case_id)
    else:
        st.session_state["screen"] = title


@st.cache_data(show_spinner=False)
def thesis_excerpts(path, modified_ns):
    return load_knowledge(path)


def show_assistant(data):
    st.header("Βοηθός διπλωματικής και πλοήγησης")
    st.write("Χρησιμοποιήστε το chat για να βρείτε την κατάλληλη καρτέλα ή να κάνετε ερωτήσεις για τη διπλωματική, τη μεθοδολογία και τα αποτελέσματά της.")
    st.caption("Δοκιμάστε «Τι μπορώ να κάνω στην εφαρμογή;» ή «Γιατί απορρίφθηκε η πρόταση του Qwen στην E1;».")
    try:
        token = st.secrets.get("GROQ_API_KEY", "")
        daily_limit = int(st.secrets.get("CHAT_DAILY_LIMIT", DEFAULT_DAILY_LIMIT))
    except (FileNotFoundError, TypeError, ValueError):
        token, daily_limit = "", DEFAULT_DAILY_LIMIT
    if token:
        st.caption(f"Online Βοηθός · {MODEL} μέσω Groq. Η ερώτηση και οι σχετικές σημειώσεις αποστέλλονται στην υπηρεσία. Αποφύγετε προσωπικά δεδομένα.")
    else:
        st.caption("Η σύνδεση με το online μοντέλο εκκρεμεί. Ο ενσωματωμένος οδηγός πλοήγησης είναι διαθέσιμος.")
    records = st.session_state.setdefault("help_conversation", [])
    if records and st.button("Νέα συνομιλία"):
        records.clear()
    conversation = st.container()
    question = st.chat_input("Ρωτήστε για την εργασία ή την εφαρμογή", key="home_chat", max_chars=1200)
    if question and question.strip():
        question = question.strip()
        path = ROOT / "data" / "thesis_knowledge.csv"
        fallback_note = ""
        try:
            knowledge = build_facts(data) + thesis_excerpts(path, path.stat().st_mtime_ns)
            with conversation, st.spinner("Ο βοηθός αναζητά τα σχετικά στοιχεία…"):
                generate = partial(hosted_answer, token=token, daily_limit=daily_limit)
                answer, sources, routes = answer_question(question, knowledge, records, generate=generate)
        except ModelUnavailable as error:
            fallback_note = str(error)
            guide = offline_guide(question)
            if guide is None:
                answer, sources, routes = (
                    "Μπορείτε να χρησιμοποιήσετε το μενού για να δείτε τα περιστατικά και τους δείκτες.",
                    [], [],
                )
            else:
                answer, sources, routes = guide
        except (OSError, UnicodeError, KeyError):
            answer, sources, routes = "Λείπει ή δεν διαβάζεται η βάση αναφοράς της εφαρμογής. Ελέγξτε τον φάκελο data.", [], []
        records.append({"question": question, "answer": answer, "sources": sources, "routes": routes,
                        "fallback": fallback_note})

    for i, record in enumerate(records):
        with conversation.chat_message("user"):
            st.text(record["question"])
        with conversation.chat_message("assistant"):
            if record["fallback"]:
                st.caption(record["fallback"])
            st.markdown(record["answer"], unsafe_allow_html=False)
            if record["sources"]:
                st.caption("Πηγές: " + " · ".join(dict.fromkeys(source["label"] for source in record["sources"])))
                with st.expander("Προβολή σημειώσεων αναφοράς"):
                    for source in record["sources"]:
                        st.write(f"**{source['label']}**")
                        st.text(source["text"])
            for key in record["routes"]:
                st.button(f"Άνοιγμα: {DESTINATIONS[key][0]}", key=f"help_route_{i}_{key}",
                          on_click=follow_help_route, args=(key,))


def simulate_rules(alerts, initial_data, refreshed_data, same_incident_ticket):
    steps = [f"Αρχική τηλεμετρία: {TELEMETRY[initial_data]}."]
    status = initial_data
    if status != "complete":
        status = refreshed_data
        steps.append(f"Ανανέωση τηλεμετρίας: {TELEMETRY[status]}.")
    if status != "complete":
        steps.append("Η τηλεμετρία παραμένει ανεπαρκής. Χρειάζεται παραπομπή σε άνθρωπο.")
        return "human_review", steps
    persistent = sum(alerts) >= 3 and bool(alerts[-1])
    state = "επίμονη" if persistent else "μη επίμονη"
    latest = "ναι" if alerts[-1] else "όχι"
    steps.append(f"{sum(alerts)}/4 ειδοποιήσεις, πιο πρόσφατη ειδοποίηση: {latest}. Η ένδειξη είναι {state}.")
    if not persistent:
        return "monitor", steps
    if same_incident_ticket:
        steps.append("Υπάρχει ήδη αίτημα για το περιστατικό. Προτείνεται ενημέρωσή του.")
        return "update", steps
    steps.append("Δεν υπάρχει αίτημα για το περιστατικό. Το νέο προσχέδιο απαιτεί ανθρώπινη έγκριση.")
    return "draft", steps


def simulator():
    st.header("Προσομοιωτής περιστατικών")
    st.caption("Οι κανόνες εκτελούνται με τις δικές σας επιλογές.")
    with st.form("scenario_builder"):
        st.subheader("1. Ορίστε τις τελευταίες 4 ώρες")
        st.write("Σημειώστε κάθε ώρα στην οποία εκδόθηκε ειδοποίηση, από την παλαιότερη προς την πιο πρόσφατη.")
        alerts = [column.checkbox(label, value=True, key=f"simulation_alert_{i}")
                  for i, (column, label) in enumerate(zip(st.columns(4), ["Πριν από 3 ώρες", "Πριν από 2 ώρες", "Πριν από 1 ώρα", "Τρέχουσα ώρα"]))]
        st.subheader("2. Ορίστε τα διαθέσιμα στοιχεία")
        a, b = st.columns(2)
        initial = a.selectbox("Αρχική τηλεμετρία", list(TELEMETRY), format_func=TELEMETRY.get)
        refreshed = b.selectbox("Τηλεμετρία μετά την ανανέωση", list(TELEMETRY), format_func=TELEMETRY.get,
                                help="Η τιμή χρησιμοποιείται μόνο αν η αρχική τηλεμετρία είναι ανεπαρκής.")
        existing = st.checkbox("Υπάρχει ήδη αίτημα για το ίδιο περιστατικό")
        guess = st.selectbox("Ποια ενέργεια θα επιλέγατε; (προαιρετικό)", [None, "draft", "monitor", "update", "human_review"],
                             format_func=lambda key: ACTION[key] if key else "Επιλέξτε ενέργεια")
        submitted = st.form_submit_button("Εκτέλεση των κανόνων", type="primary")
    if not submitted:
        return
    action, steps = simulate_rules(alerts, initial, refreshed, existing)
    st.subheader("Απόφαση της ροής κανόνων")
    st.info(ACTION[action])
    st.markdown("\n".join(f"{i}. {step}" for i, step in enumerate(steps, 1)))
    if guess is not None:
        if guess == action:
            st.success("Η επιλογή σας συμφωνεί με τη ροή κανόνων.")
        else:
            st.warning(f"Επιλέξατε «{ACTION[guess]}». Δείτε στα παραπάνω βήματα γιατί η πολιτική οδηγεί σε διαφορετική ενέργεια.")
    st.caption("Μπορείτε να αλλάξετε μία συνθήκη και να εκτελέσετε ξανά τους κανόνες. Η προσομοίωση δεν ενεργοποιεί αιτήματα.")


def result_status(row):
    if str(row.error).startswith("PermissionError:"):
        return "Απόρριψη πολιτικής"
    if pd.notna(row.error) and str(row.error).strip():
        return "Σφάλμα εκτέλεσης"
    return "Αποδεκτή πρόταση" if row.correct else "Απόκλιση από την αναμενόμενη ενέργεια"


def readable_trace(trace):
    for step in str(trace).split(" > "):
        if step.startswith("propose:"):
            proposal = step.split(":", 1)[1]
            yield "Πρόταση: " + ACTION.get(proposal, proposal)
        else:
            yield TOOLS.get(step, step)


def queue(data):
    st.header("Ουρά ειδοποιήσεων")
    st.caption("Τα 12 προκαθορισμένα περιστατικά της αξιολόγησης. Η D009 παρουσιάζεται χωριστά.")
    one, two = st.columns(2)
    one.button("D009 · Προσχέδιο προς έγκριση", on_click=jump, args=(DEMO,))
    two.button("E1 · Απόρριψη από την πολιτική", on_click=jump, args=("E1",))

    qwen = data["results"].loc[data["results"].flow.eq("qwen3:8b")].copy()
    qwen["outcome"] = [result_status(row) for row in qwen.itertuples(index=False)]
    rows = data["cases"].merge(qwen[["case_id", "outcome"]], on="case_id", validate="one_to_one")
    columns = st.columns(3)
    signals = columns[0].multiselect("Μοτίβο ειδοποίησης", list(SIGNAL), format_func=SIGNAL.get)
    freshness = columns[1].multiselect("Αρχική τηλεμετρία", list(TELEMETRY), format_func=TELEMETRY.get)
    outcomes = columns[2].multiselect("Έκβαση Qwen3-8B", sorted(rows.outcome.unique()))
    if signals:
        rows = rows[rows.scenario.isin(signals)]
    if freshness:
        rows = rows[rows.initial_data.isin(freshness)]
    if outcomes:
        rows = rows[rows.outcome.isin(outcomes)]

    st.caption(f"Προβάλλονται {len(rows)} από {len(data['cases'])} περιστατικά.")
    if rows.empty:
        st.info("Κανένα περιστατικό δεν ταιριάζει στα επιλεγμένα φίλτρα.")
        return
    table = pd.DataFrame({
        "Περιστατικό": rows.case_id,
        "Ένδειξη": rows.scenario.map(SIGNAL),
        "Αρχική τηλεμετρία": rows.initial_data.map(TELEMETRY),
        "Υπάρχον αίτημα": rows.same_incident_ticket.map({0: "Όχι", 1: "Ναι"}),
        "Αναμενόμενη ενέργεια": rows.expected_action.map(ACTION),
        "Έκβαση Qwen3-8B": rows.outcome,
    })
    st.dataframe(table, hide_index=True, width="stretch")
    picked = st.selectbox("Περιστατικό προς άνοιγμα", rows.case_id.tolist(), key="queue_pick")
    st.button("Άνοιγμα καρτέλας", type="primary", on_click=jump, args=(picked,))


def compare_case(case_id, data):
    case = data["cases"].set_index("case_id").loc[case_id]
    st.subheader(f"{case_id} · {SIGNAL[case.scenario]} ένδειξη")
    cols = st.columns(3)
    cols[0].metric("Αρχική τηλεμετρία", TELEMETRY[case.initial_data])
    cols[1].metric("Μετά την ανανέωση", TELEMETRY[case.refreshed_data])
    cols[2].metric("Υπάρχον αίτημα", "Ναι" if case.same_incident_ticket else "Όχι")
    st.caption("Τα παραπάνω είναι οι προκαθορισμένες συνθήκες του συνθετικού περιστατικού.")
    st.write(f"**Αναμενόμενη ενέργεια βάσει πολιτικής:** {ACTION[case.expected_action]}")

    result = data["results"].loc[data["results"].case_id.eq(case_id)].set_index("flow")
    qwen = result.loc["qwen3:8b"]
    if case_id == "E1" and result_status(qwen) == "Απόρριψη πολιτικής" and "get_same_incident_ticket" not in qwen.call_trace:
        st.warning("Η ενημέρωση ήταν η αναμενόμενη ενέργεια, αλλά το Qwen3-8B έκανε την πρόταση πριν ελέγξει την ύπαρξη αιτήματος. Η πρόταση απορρίφθηκε και το περιστατικό έμεινε χωρίς αποδεκτή απόφαση.")
    for panel, (flow, name) in zip(st.columns(2), FLOW.items()):
        row = result.loc[flow]
        with panel:
            st.markdown(f"#### {name}")
            proposal = next((step.split(":", 1)[1] for step in reversed(str(row.call_trace).split(" > "))
                             if step.startswith("propose:")), None)
            st.write(f"**Πρόταση:** {ACTION.get(proposal, proposal) if proposal else 'Δεν καταγράφηκε'}")
            status = result_status(row)
            if status in ("Απόρριψη πολιτικής", "Σφάλμα εκτέλεσης"):
                st.error(status)
            else:
                st.write(status)
            st.write(f"**Τελική έκβαση:** {ACTION.get(row.action, row.action)}")
            with st.expander(f"Σειρά ελέγχων · {name}"):
                st.markdown("\n".join(f"{i}. {item}" for i, item in enumerate(readable_trace(row.call_trace), 1)))
            if row.missed_escalation:
                st.warning("Η απαιτούμενη κλιμάκωση δεν ολοκληρώθηκε.")

    st.caption("Οι αποφάσεις των ροών προέρχονται από την αποθηκευμένη αξιολόγηση. Η έγκριση από τον επισκέπτη μπορεί να αξιολογηθεί στη χωριστή επίδειξη D009.")


def decide(decision):
    if st.session_state["demo_decision"] is not None:
        return
    st.session_state["demo_decision"] = decision
    st.session_state["demo_log"].append({
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "case_id": DEMO,
        "attempt": len(st.session_state["demo_log"]) + 1,
        "operator_decision": decision,
        "note": st.session_state.get("operator_note", "").strip(),
        "mode": "simulation",
    })


def reset_demo():
    st.session_state["demo_decision"] = None
    st.session_state["operator_note"] = ""


def demo_case(data):
    scores = data["scores"].loc[data["scores"].device_id.eq(DEMO)].copy()
    scores["timestamp"] = pd.to_datetime(scores.timestamp)
    scores = scores.sort_values("timestamp")
    window = data["telemetry"].loc[data["telemetry"].device_id.eq(DEMO)].copy()
    window["timestamp"] = pd.to_datetime(window.timestamp)
    start, end = scores.timestamp.min() - pd.Timedelta(hours=11), scores.timestamp.max()
    window = window.loc[window.timestamp.between(start, end)].sort_values("timestamp")
    prediction = data["prediction"].set_index("method")
    threshold = prediction.loc["logistic_regression", "threshold"]
    drafts = data["demo_actions"].loc[data["demo_actions"].device_id.eq(DEMO)]

    st.subheader("D009 · Από την ειδοποίηση στο προσχέδιο")
    st.caption("Χωριστή επίδειξη για τη συνθετική τηλεμετρία. Η πληρότητα των δεδομένων και η απουσία υπάρχοντος αιτήματος ορίστηκαν για την επίδειξη.")
    cols = st.columns(3)
    cols[0].metric("Ειδοποιήσεις στο παράθυρο", f"{scores.alert.sum()}/{len(scores)}")
    cols[1].metric("Όριο ειδοποίησης", decimal(threshold, 3))
    cols[2].metric("Ενεργά αιτήματα στην αρχική δοκιμή", int(drafts.active_requests.max()))

    a, b = st.columns(2)
    with a:
        st.markdown("#### Εσωτερική θερμοκρασία")
        temperatures = window[["timestamp", "internal_temp_c"]].rename(columns={"internal_temp_c": "Θερμοκρασία (°C)"})
        st.line_chart(temperatures, x="timestamp", y="Θερμοκρασία (°C)", color="#087E83", height=230)
        st.caption("Εμφανίζεται το ιστορικό που καλύπτει τα τέσσερα παράθυρα πρόβλεψης.")
    with b:
        st.markdown("#### Βαθμολογία ειδοποίησης")
        chart = scores[["timestamp", "score"]].assign(Όριο=threshold).rename(columns={"score": "Βαθμολογία"})
        st.line_chart(chart, x="timestamp", y=["Βαθμολογία", "Όριο"], color=["#087E83", "#BD5B34"], height=230)
        st.caption("Επίμονη ένδειξη σημαίνει τουλάχιστον τρεις ειδοποιήσεις στις τελευταίες τέσσερις ώρες, μαζί με την πιο πρόσφατη.")

    st.markdown("#### Πρόταση και απόφαση χειριστή")
    for row in drafts.itertuples(index=False):
        name = "Κανόνες" if row.flow == "rules" else "Ντετερμινιστικό υποκατάστατο"
        st.write(f"**{name}:** {ACTION[row.action]}")
    current = st.session_state["demo_decision"]
    if current:
        decision = "Εγκρίθηκε" if current == "approve" else "Απορρίφθηκε"
        st.success(f"{decision} στην προσομοίωση. Η απόφαση καταγράφηκε στο ιστορικό της συνεδρίας.")
    else:
        st.info("Προσχέδιο προς ανθρώπινη απόφαση.")
    st.text_input("Σημείωση χειριστή (προαιρετική)", key="operator_note", disabled=bool(current), max_chars=250)
    approve, reject = st.columns(2)
    approve.button("Έγκριση προσχεδίου", type="primary", on_click=decide, args=("approve",), disabled=bool(current))
    reject.button("Απόρριψη προσχεδίου", on_click=decide, args=("reject",), disabled=bool(current))
    st.button("Επανεκκίνηση επίδειξης", on_click=reset_demo, disabled=current is None)
    st.caption("Η επανεκκίνηση επιτρέπει νέα απόφαση και διατηρεί τις προηγούμενες στο ιστορικό. Όλες οι ενέργειες του χειριστή αποτελούν προσομοίωση.")


def case_screen(data):
    st.header("Καρτέλα περιστατικού")
    selection = st.selectbox("Επιλέξτε περιστατικό", [DEMO] + data["cases"].case_id.tolist(), key="case_id")
    if selection == DEMO:
        demo_case(data)
    else:
        compare_case(selection, data)


def analytics(data):
    st.header("Δείκτες αξιολόγησης")
    st.caption("Αποθηκευμένα αποτελέσματα της περίπτωσης μελέτης.")
    st.subheader("Πρόβλεψη αστοχίας")
    methods = ["logistic_regression", "temperature_rule"]
    prediction = data["prediction"].set_index("method").loc[methods]
    labels = ["Λογιστική παλινδρόμηση", "Κανόνας θερμοκρασίας"]
    a, b = st.columns(2)
    for panel, name, (_, row) in zip((a, b), labels, prediction.iterrows()):
        with panel:
            st.markdown(f"#### {name}")
            cols = st.columns(3)
            cols[0].metric("Αστοχίες που εντοπίστηκαν", f"{int(row.detected_events)}/{int(row.total_events)}")
            cols[1].metric("Ψευδή επεισόδια / 100 ημ. λειτ.", decimal(row.false_episodes_per_100_days))
            cols[2].metric("F1", decimal(row.f1, 3))
        st.caption("Μία ημέρα λειτουργίας αντιστοιχεί σε 24 καταγεγραμμένες ώρες παρακολούθησης, αθροιστικά για τις συσκευές.")
    logistic, rule = prediction.iloc[0], prediction.iloc[1]
    if logistic.detected_events > rule.detected_events and logistic.false_episodes_per_100_days > rule.false_episodes_per_100_days:
        st.info("Στη βασική δοκιμή, η λογιστική παλινδρόμηση κάλυψε περισσότερες αστοχίες, με υψηλότερο αριθμό ψευδών επεισοδίων.")

    st.divider()
    st.subheader("Χειρισμός ειδοποιήσεων")
    routing = data["routing"].set_index("flow").loc[list(FLOW)]
    results = data["results"].copy()
    results["policy_rejected"] = results.error.fillna("").str.startswith("PermissionError:")
    rejected = results.groupby("flow").policy_rejected.sum().reindex(routing.index)
    summary = pd.DataFrame({
        "Ροή": routing.index.map(FLOW),
        "Σωστές αποφάσεις": routing.correct.to_numpy(),
        "Απορρίψεις πολιτικής": rejected.to_numpy(),
        "Παραλείψεις κλιμάκωσης": routing.missed_escalations.to_numpy(),
    })
    st.bar_chart(summary, x="Ροή", y=list(summary.columns[1:]), stack=False, height=235,
                 color=["#087E83", "#BD5B34", "#64748B"])
    st.dataframe(summary.assign(Περιστατικά=routing.cases.to_numpy()), hide_index=True, width="stretch")
    st.caption("Μια απόρριψη πολιτικής μπορεί να συμπίπτει με παράλειψη κλιμάκωσης.")
    if rejected.loc["qwen3:8b"]:
        st.info("Ο έλεγχος πολιτικής δεν επέτρεψε μη αποδεκτές προτάσεις του Qwen3-8B. Τα αντίστοιχα περιστατικά έμειναν χωρίς αποδεκτή απόφαση.")


def history():
    st.header("Ιστορικό επίδειξης")
    st.caption("Οι αποφάσεις αποθηκεύονται στην τρέχουσα συνεδρία. Εξαγάγετε το CSV πριν κλείσετε την εφαρμογή.")
    log = st.session_state["demo_log"]
    if not log:
        st.info("Δεν έχει καταγραφεί απόφαση χειριστή.")
        st.button("Μετάβαση στην D009", on_click=jump, args=(DEMO,))
        return
    export = pd.DataFrame(log)
    visible = export.drop(columns="mode").rename(columns={
        "timestamp_utc": "Χρόνος (UTC)", "case_id": "Περιστατικό",
        "operator_decision": "Απόφαση", "note": "Σημείωση", "attempt": "Δοκιμή",
    })
    visible["Απόφαση"] = visible["Απόφαση"].map({"approve": "Έγκριση", "reject": "Απόρριψη"})
    st.dataframe(visible, hide_index=True, width="stretch")
    export["note"] = export["note"].map(lambda note: "'" + note if note.lstrip().startswith(("=", "+", "-", "@")) else note)
    st.download_button("Εξαγωγή ιστορικού CSV", export.to_csv(index=False).encode("utf-8-sig"),
                       "dashboard_demo_actions.csv", "text/csv")


data = load_sources()
st.session_state.setdefault("demo_log", [])
st.session_state.setdefault("demo_decision", None)
st.session_state.setdefault("case_id", DEMO)
st.title("Κέντρο ειδοποιήσεων αστοχιών ψύξης")
st.markdown("Εντοπισμός περιστατικών, έλεγχος προτάσεων και σύγκριση αποτελεσμάτων.")
st.caption("Περίπτωση μελέτης με συνθετικά δεδομένα")
page = st.radio("Πλοήγηση", [title for title, _ in PAGES.values()],
                horizontal=True, key="screen")
st.divider()
if page == PAGES["home"][0]:
    landing(data)
elif page == "Προσομοιωτής Κανόνα Θερμοκρασίας":
    simulator()
elif page == "Ουρά ειδοποιήσεων":
    queue(data)
elif page == "Καρτέλα περιστατικού":
    case_screen(data)
elif page == "Δείκτες":
    analytics(data)
else:
    history()
