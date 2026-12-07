import streamlit as st


def render() -> None:
    st.title("Practice")
    st.caption("Create a question, try to answer it, then reveal your answer.")

    with st.form("practice_card_form"):
        question = st.text_area("Question", max_chars=2000)
        answer = st.text_area("Answer", max_chars=2000)
        submitted = st.form_submit_button("Create card", type="primary")

    if submitted:
        if not question.strip() or not answer.strip():
            st.error("Enter both a question and an answer.")
        else:
            st.session_state["practice_card"] = (question.strip(), answer.strip())
            st.session_state["practice_revealed"] = False

    card = st.session_state.get("practice_card")
    if card is not None:
        st.subheader("Your question")
        st.write(card[0])
        if st.button("Reveal answer", key="practice_reveal"):
            st.session_state["practice_revealed"] = True
        if st.session_state.get("practice_revealed", False):
            st.subheader("Answer")
            st.write(card[1])
        if st.button("Clear card", key="practice_clear"):
            del st.session_state["practice_card"]
            st.session_state["practice_revealed"] = False
            st.rerun()

    st.caption("The card is temporary and is not saved after the session ends.")
