import asyncio
import requests
import re
import aiohttp
from datetime import datetime
from flask import Flask, request, jsonify
import google.generativeai as genai

app = Flask(__name__)

MAPS_API_KEY = "AIzaSyDrLHe1dTTc78XG7lznF0fWF0o5uKR6HXA"  
GENAI_API_KEY = "AIzaSyD3FfZW4oj1w1Q9T5aCUi_QZmeLJInkkqE"      

genai.configure(api_key=GENAI_API_KEY)
model = genai.GenerativeModel('gemini-2.5-flash')


async def extract_emails_from_website(session, url):
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        async with session.get(url, timeout=10, headers=headers) as response:
            if response.status != 200:
                return []
            html = await response.text()
            
            email_pattern = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
            potential_emails = re.findall(email_pattern, html)
            
            valid_emails = []
            for email in potential_emails:
                if any(ext in email.lower() for ext in ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.js', '.css']):
                    continue
                if len(email) > 50:
                    continue
                domain_part = email.split('@')[1] if '@' in email else ''
                if not re.match(r'^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', domain_part):
                    continue
                valid_emails.append(email)
            
            return list(set(valid_emails))
    except Exception as e:
        print(f"Error extracting emails from {url}: {e}")
        return []

async def fetch_leads(industry, location, product_info):
    base_url = "https://maps.googleapis.com/maps/api/place/textsearch/json"
    query = f"{industry} in {location}"
    params = {
        "query": query,
        "key": MAPS_API_KEY
    }
    
    response = requests.get(base_url, params=params)
    response.raise_for_status()  # This will raise an error for bad responses
    places = response.json().get("results", [])

    leads = []
    async with aiohttp.ClientSession() as session:
        tasks = []
        for place in places:
            place_id = place.get("place_id")
            details_url = "https://maps.googleapis.com/maps/api/place/details/json"
            details_params = {
                "place_id": place_id,
                "fields": "name,formatted_address,website,formatted_phone_number,rating,user_ratings_total,opening_hours,geometry",
                "key": MAPS_API_KEY
            }
            # Also using a sync request here for simplicity
            details_resp = requests.get(details_url, params=details_params)
            details = details_resp.json().get("result", {})
            website = details.get("website")

            email_task = asyncio.create_task(extract_emails_from_website(session, website)) if website else None
            tasks.append({'place': place, 'details': details, 'website': website, 'email_task': email_task})

        # Await all email extraction tasks
        for task_info in tasks:
            emails = []
            if task_info['email_task']:
                emails = await task_info['email_task']

            place = task_info['place']
            details = task_info['details']
            
            leads.append({
                'CompanyName': place.get("name"),
                'Address': place.get("formatted_address"),
                'Website': task_info['website'] or "",
                'PhoneNumber': details.get("formatted_phone_number", ""),
                'BusinessType': industry,
                # Removed GoogleRating field
                'BusinessStatus': place.get('business_status', 'UNKNOWN'),
                'Emails': ", ".join(emails) if emails else "",
                'OpeningHours': ", ".join(details.get("opening_hours", {}).get("weekday_text", [])),
                # Previously removed Source, Latitude, and Longitude fields
            })
    return leads

# --- API Endpoint Definition ---
@app.route("/generate", methods=["POST"])
def generate_leads_endpoint():
    """
    API endpoint to generate B2B leads.
    Expects a JSON payload with 'industry', 'location', and 'product_info'.
    """
    if not request.is_json:
        return jsonify({"error": "Missing JSON in request"}), 400

    data = request.get_json()
    industry = data.get("industry")
    location = data.get("location")
    product_info = data.get("product_info")

    if not all([industry, location, product_info]):
        return jsonify({"error": "Missing required fields: 'industry', 'location', 'product_info'"}), 400

    try:
        # Run the async function to fetch leads
        leads_result = asyncio.run(fetch_leads(industry, location, product_info))
        return jsonify({"leads": leads_result})
    except Exception as e:
        print(f"An error occurred: {e}")
        return jsonify({"error": "Failed to generate leads", "details": str(e)}), 500

# --- Main execution ---
if __name__ == "__main__":
    import streamlit as st
    
    st.title("B2B Lead Generator")
    
    with st.form("lead_form"):
        industry = st.text_input("Industry", placeholder="Software Development")
        location = st.text_input("Location", placeholder="San Francisco, CA")
        product_info = st.text_area("Product Information", placeholder="Describe your product or service")
        submitted = st.form_submit_button("Generate Leads")
    
    if submitted:
        st.info("Generating leads... This may take a moment.")
        try:
            leads_result = asyncio.run(fetch_leads(industry, location, product_info))
            st.success(f"Found {len(leads_result)} potential leads!")
            st.json(leads_result)
        except Exception as e:
            st.error(f"An error occurred: {str(e)}")