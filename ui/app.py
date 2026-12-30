from datetime import date

import streamlit as st
from dotenv import load_dotenv

from utils import auth
from utils.api import call

load_dotenv()
st.set_page_config(page_title="ShelfSense", page_icon="🍽️")
st.title("🍽️ ShelfSense")

if "token" not in st.session_state:
    mode = st.radio("Account", ["Sign in", "Sign up", "Confirm email"], horizontal=True)
    email = st.text_input("Email")
    if mode == "Confirm email":
        code = st.text_input("Code from your email")
    else:
        password = st.text_input("Password", type="password", help="10+ characters with a lowercase letter and a number")
    if st.button(mode):
        try:
            if mode == "Sign in":
                st.session_state.token = auth.sign_in(email, password)
                st.rerun()
            elif mode == "Sign up":
                auth.sign_up(email, password)
                st.success("Check your email for a code, then choose 'Confirm email'.")
            else:
                auth.confirm(email, code)
                st.success("Confirmed. You can sign in.")
        except Exception as exc:
            st.error(str(exc))
    st.stop()

token = st.session_state.token
if st.sidebar.button("Sign out"):
    del st.session_state.token
    st.rerun()

with st.form("add", clear_on_submit=True):
    name = st.text_input("Item", max_chars=100)
    expires = st.date_input("Expires", min_value=date.today())
    quantity = st.text_input("Quantity", max_chars=100)
    if st.form_submit_button("Add"):
        try:
            call(token, "POST", "/items", item_name=name, expiry_date=expires.isoformat(), quantity=quantity)
        except Exception as exc:
            st.error(f"Could not add: {exc}")

try:
    items = sorted(call(token, "GET", "/items"), key=lambda i: i["expiry_date"])
except Exception as exc:
    st.error(f"Could not load items. Try signing out and in again. ({exc})")
    st.stop()

for item in items:
    iid = item["item_id"]
    days = (date.fromisoformat(item["expiry_date"]) - date.today()).days
    state = "❌ expired" if days < 0 else "⚠️ expiring soon" if days <= 3 else "✅ fresh"
    with st.expander(f"{item['item_name']} · {item['expiry_date']} · {state}"):
        new_date = st.date_input("Expires", date.fromisoformat(item["expiry_date"]), key=f"d{iid}")
        new_qty = st.text_input("Quantity", item["quantity"], key=f"q{iid}")
        save, delete = st.columns(2)
        if save.button("Save", key=f"s{iid}"):
            call(token, "PATCH", f"/items/{iid}", expiry_date=new_date.isoformat(), quantity=new_qty)
            st.rerun()
        if delete.button("Delete", key=f"x{iid}"):
            call(token, "DELETE", f"/items/{iid}")
            st.rerun()

if items:
    st.subheader("Items by expiry date")
    counts = {}
    for item in items:
        counts[item["expiry_date"]] = counts.get(item["expiry_date"], 0) + 1
    st.bar_chart({"items": counts})
