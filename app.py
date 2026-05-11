from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from groq import Groq
import os, json, io, base64
from datetime import datetime
from functools import wraps
from duckduckgo_search import DDGS
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Flask-Login & DB
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "producttwin-secret-2024")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///users.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_PERMANENT"] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access Launchora AI."

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
groq_client = Groq(api_key=GROQ_API_KEY)

# ==========================
# 👤 USER MODEL
# ==========================
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __init__(self, name, email, password):
        self.name = name
        self.email = email
        self.password = password

class Simulation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    startup_name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)
    score = db.Column(db.Float, nullable=False)
    risk = db.Column(db.String(50), nullable=False)
    parameters = db.Column(db.Text, nullable=False) # JSON string
    results = db.Column(db.Text, nullable=False)    # JSON string
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __init__(self, user_id, startup_name, description, score, risk, parameters, results):
        self.user_id = user_id
        self.startup_name = startup_name
        self.description = description
        self.score = score
        self.risk = risk
        self.parameters = parameters
        self.results = results

    @property
    def results_json(self):
        try:
            return json.loads(self.results)
        except:
            return {}

    user = db.relationship('User', backref=db.backref('simulations', lazy=True, cascade="all, delete-orphan"))

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


with app.app_context():
    db.create_all()

# ==========================
# 🔍 REAL-TIME DATA ENGINE
# ==========================
def fetch_real_time_data(startup_name, description):
    """Fetches real-time market data snippets using DuckDuckGo with deep search fallbacks."""
    results = []
    try:
        from duckduckgo_search import DDGS
        import time
        
        # Normalize description for better searching
        clean_desc = description.replace('"', '').replace("'", "").strip()
        if len(clean_desc) > 60:
            # If too long, use only the first few keywords
            search_desc = " ".join(clean_desc.split()[:8])
        else:
            search_desc = clean_desc

        search_targets = [
            f"{search_desc} startups",
            f"existing products for {search_desc}",
            f"{search_desc} niche competitors India"
        ]
        
        with DDGS() as ddgs:
            for query in search_targets:
                if len(results) >= 6: break
                try:
                    # Try with broad region first for speed/reliability
                    response = ddgs.text(
                        query,
                        region='wt-wt',
                        safesearch='off',
                        max_results=3
                    )
                    
                    if response:
                        for r in response:
                            if r.get('body') and r.get('title'):
                                results.append({
                                    "title": r['title'],
                                    "snippet": r['body'],
                                    "link": r.get('href') or r.get('link')
                                })
                    
                    # If still no results, try without safesearch or different region
                    if not results:
                        response_alt = ddgs.text(query, region='us-en', max_results=2)
                        if response_alt:
                            for r in response_alt:
                                results.append({"title": r['title'], "snippet": r['body'], "link": r['href']})

                    time.sleep(0.3)
                except Exception as inner_e:
                    print(f"Search Query Failed ({query}): {inner_e}")
                    continue
        
        # Deduplicate results by title
        unique_results = []
        seen_titles = set()
        for r in results:
            if r['title'] not in seen_titles:
                unique_results.append(r)
                seen_titles.add(r['title'])
        
        return unique_results[:5]

    except Exception as e:
        print(f"Critical Search Engine Error: {e}")
        return []

# ==========================
# 📊 DIGITAL TWIN SIMULATION
# ==========================
def simulate_digital_twin(price, demand, competition, budget, scenario, market_size=500, real_time_data=None, estimates=None):
    """Generates a multi-scenario 12-month simulation."""
    # Adjust base parameters based on real-time context
    if real_time_data:
        context_str = " ".join([r['snippet'].lower() for r in real_time_data])
        comp_mentions = context_str.count("competit")
        demand_mentions = context_str.count("demand") + context_str.count("growth")
        if comp_mentions > 3: competition = min(100, competition + 10)
        if demand_mentions > 3: demand = min(100, demand + 15)

    scenarios = ["conservative", "balanced", "viral", "crash"]
    full_results = {}

    for sc in scenarios:
        # Realistic Market Penetration
        penetration_rate = 0.01 
        if estimates and "estimated_penetration_yr1" in estimates:
            penetration_rate = estimates["estimated_penetration_yr1"] / 100
        else:
            penetration_rate = (demand / 100) * 0.02
            
        base_monthly_units = (market_size * penetration_rate) / 12
        cost_per_unit = price * 0.40 
        monthly_marketing_cost = budget 
        fixed_overhead = 50000 + (budget * 0.05) 
        
        sim_data = []
        for month in range(1, 13):
            # S-Curve Logic per scenario
            if sc == "viral":
                midpoint, k, limit = 4, 0.9, 5.0
            elif sc == "conservative":
                midpoint, k, limit = 8, 0.3, 1.2
            elif sc == "crash":
                midpoint, k, limit = 5, 0.4, 0.6 # Decay scenario
            else: # Balanced
                midpoint, k, limit = 6, 0.5, 2.5

            lifecycle = 0.1 + (limit - 0.1) / (1 + np.exp(-k * (month - midpoint)))
            mkt_impact = 1.0 + (np.log1p(budget / 10000) * 0.2)
            comp_resistance = 1.0 - (competition / 200) 

            units_sold = round(base_monthly_units * lifecycle * mkt_impact * comp_resistance)
            # Add some randomness for realism
            units_sold = round(units_sold * np.random.uniform(0.9, 1.1))
            
            revenue = units_sold * price
            profit = revenue - (units_sold * cost_per_unit) - monthly_marketing_cost - fixed_overhead
            
            sim_data.append({
                "month": month,
                "profit": round(profit, 2),
                "revenue": round(revenue, 2),
                "units_sold": int(units_sold),
            })
        full_results[sc] = sim_data

    return full_results

# ==========================
# 📈 GENERATE CHART (base64)
# ==========================
def generate_profit_chart(simulation_data):
    months = [d["month"] for d in simulation_data]
    profits = [d["profit"] for d in simulation_data]
    revenues = [d["revenue"] for d in simulation_data]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
    fig.patch.set_facecolor('#020617')

    for ax in [ax1, ax2]:
        ax.set_facecolor('#0f172a')
        for spine in ax.spines.values():
            spine.set_color('#1e293b')
        ax.tick_params(colors='#94a3b8')
        ax.yaxis.label.set_color('#94a3b8')
        ax.xaxis.label.set_color('#94a3b8')
        ax.title.set_color('#f8fafc')

    profit_colors = ['#10b981' if p > 0 else '#ef4444' for p in profits]
    bars = ax1.bar(months, profits, color=profit_colors, alpha=0.9, width=0.7)
    ax1.axhline(y=0, color='#374151', linestyle='--', linewidth=1)
    ax1.set_xlabel("Month")
    ax1.set_ylabel("Profit (₹)")
    ax1.set_title("12-Month Profit Forecast", fontweight='bold', pad=15)
    ax1.set_xticks(months)

    ax2.fill_between(months, revenues, alpha=0.15, color='#6366f1')
    ax2.plot(months, revenues, color='#6366f1', linewidth=2.5, marker='o', markersize=6)
    ax2.set_xlabel("Month")
    ax2.set_ylabel("Revenue (₹)")
    ax2.set_title("12-Month Revenue Trend", fontweight='bold', pad=15)
    ax2.set_xticks(months)

    plt.tight_layout(pad=3)
    buf = io.BytesIO()
    plt.savefig(buf, format='png', dpi=150, bbox_inches='tight', facecolor='#020617')
    plt.close()
    buf.seek(0)
    return base64.b64encode(buf.read()).decode('utf-8')

# ==========================
# 🤖 GROQ AI STRATEGY
# ==========================
def generate_ai_strategy(product, description, price, demand, competition, budget, score, risk, simulation, real_time_data=None):
    try:
        peak_profit = max(d["profit"] for d in simulation)
        avg_profit = sum(d["profit"] for d in simulation) / len(simulation)
        profitable_months = sum(1 for d in simulation if d["profit"] > 0)

        rt_context = ""
        if real_time_data:
            rt_context = "Real-time Market Data & Existing Projects Found:\n"
            for r in real_time_data:
                rt_context += f"- {r['title']}: {r['snippet']}\n"

        prompt = f"""
You are an elite AI Venture Intelligence Engine powering a futuristic startup Digital Twin platform called “Launchora AI”.
Your task is to simulate the future of a startup idea like an investor, market analyst, growth strategist, and venture capitalist combined.

Analyze the startup deeply using realistic startup logic, market intelligence, business simulation, customer psychology, competitive analysis, unit economics, growth forecasting, and investor readiness.

The response MUST feel premium, futuristic, strategic, and data-driven — like a confidential investor dossier generated by an advanced AI operating system.

Startup Name: {product}
Startup Idea: {description}
Target Audience: {description}
Product Price: ₹{price}
Marketing Budget: ₹{budget}
Competition Score: {competition}/100
Demand Score: {demand}/100
Growth Velocity: Balanced

Market Context (Real-time): {json.dumps(real_time_data[:5])}

Generate a COMPLETE DIGITAL TWIN DOSSIER in STRICT JSON format. Respond ONLY with valid JSON.

{{
  "venture_initialization": {{
    "startup_name": "{product}",
    "industry": "Based on idea",
    "market_fit": "Analysis",
    "risk_level": "High/Low",
    "twin_stability": "0-100%",
    "base_valuation": "INR estimate"
  }},
  "startup_dna": {{
    "innovation_score": 0-100,
    "scalability_score": 0-100,
    "virality_score": 0-100,
    "execution_complexity": 0-100,
    "investor_attractiveness": 0-100
  }},
  "market_intelligence": {{
    "tam": "INR", "sam": "INR", "som": "INR",
    "market_sentiment": "Bullish/Neutral/Bearish",
    "best_launch_states": ["State 1", "State 2"],
    "emerging_market_opportunity": "Insight"
  }},
  "live_market_signals": {{
    "search_trend": "Trend", "social_sentiment": "Sentiment",
    "competition_heat": "Score", "consumer_interest": "Insight"
  }},
  "strategic_moat": {{
    "moat_summary": "Summary", "moat_score": 0-100,
    "unique_advantage": "Advantage", "defensibility": "Analysis"
  }},
  "competitor_battlefield": [
    {{ "competitor": "Name", "strength": "S", "weakness": "W", "disruption_vector": "V" }}
  ],
  "financial_projection": {{
    "break_even_month": "Month X", "peak_monthly_profit": "INR",
    "year_1_profit_projection": "INR", "customer_acquisition_cost": "INR",
    "expected_ltv": "INR", "profitability_outlook": "Outlook"
  }},
  "future_projection_modes": {{
    "balanced": "Scenario summary", "conservative": "Scenario summary",
    "viral": "Scenario summary", "crash": "Scenario summary"
  }},
  "startup_timeline": [
    {{ "month": "M1", "event": "E1" }}, {{ "month": "M3", "event": "E2" }}
  ],
  "risk_heatmap": {{
    "market_risk": "Analysis", "financial_risk": "Analysis",
    "competition_risk": "Analysis", "execution_risk": "Analysis"
  }},
  "failure_prediction": {{
    "critical_failure_point": "Point", "most_likely_failure_month": "Month",
    "failure_reason": "Reason", "survival_strategy": "Strategy"
  }},
  "smart_recommendations": {{
    "best_pricing_strategy": "Strategy", "best_growth_channel": "Channel",
    "best_customer_acquisition_strategy": "Strategy", "recommended_business_model": "Model"
  }},
  "execution_protocol": {{
    "days_1_30": "Phase 1", "days_31_60": "Phase 2", "days_61_90": "Phase 3"
  }},
  "ai_ceo_advice": ["Advice 1", "Advice 2", "Advice 3"],
  "investor_verdict": {{
    "vc_readiness_score": 0-100, "investor_summary": "Summary",
    "final_verdict": "Verdict", "launch_recommendation": "Launch/Pivot/Abandon"
  }}
}}"""


        response = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": "You are a senior VC and market strategist. Respond only with valid JSON."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=1500,
        )
        content = response.choices[0].message.content.strip()
        # Find JSON block if AI included text
        if "{" in content and "}" in content:
            start = content.find("{")
            end = content.rfind("}") + 1
            content = content[start:end]
        
        return json.loads(content)
    except Exception as e:
        print("Groq ERROR:", e)
        return {
            "summary": f"Error: {str(e)[:100]}",
            "ai_insight": "Fix API key to get insights.",
            "existing_competitors": [],
            "competitive_edge": "N/A",
            "improvement_suggestions": [],
            "top_risks": ["API issue"], "quick_wins": ["Fix API"],
            "90_day_plan": ["Fix API"], "pricing_advice": "N/A",
            "marketing_advice": "N/A", "competitive_moat": "N/A",
            "dos": [], "donts": [], "innovation_addons": []
        }


# ==========================
# 🔐 AUTH ROUTES
# ==========================
@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("home"))
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, password):
            login_user(user, remember=False)
            return redirect(url_for("home"))
        flash("Invalid email or password.")
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("home"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        if not name or not email or not password:
            flash("All fields are required.")
        elif password != confirm:
            flash("Passwords do not match.")
        elif User.query.filter_by(email=email).first():
            flash("Email already registered.")
        else:
            user = User(name=name, email=email, password=generate_password_hash(password))
            db.session.add(user)
            db.session.commit()
            login_user(user)
            return redirect(url_for("home"))
    return render_template("register.html")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))

# ==========================
# 🤖 PARAMETER ESTIMATION
# ==========================
def estimate_product_parameters(startup_name, description, real_time_data):
    """Uses AI to estimate launch parameters based on startup name and product details."""
    try:
        rt_context = "Real-time Market Data snippets:\n"
        for r in real_time_data[:3]:
            rt_context += f"- {r['title']}: {r['snippet']}\n"

        prompt = f"""Analyze this startup concept for the Indian market:
Startup Name: {startup_name}
Product Description: {description}

{rt_context}

Estimate realistic launch parameters.
Respond ONLY with this JSON:
{{
  "estimated_price": float (suggested per unit price in ₹),
  "estimated_demand": float (0-100),
  "estimated_competition": float (0-100),
  "suggested_monthly_budget": float (marketing spend in ₹),
  "market_size_annual": float (Total Addressable Market in units for India),
  "estimated_penetration_yr1": float (realistic % of market share, usually 0.1% to 2%),
  "suggested_scenario": "normal" | "aggressive_marketing" | "price_drop" | "market_expansion" | "viral_growth",
  "seasonal_peak_months": [int] (list of months 1-12 where sales peak, e.g. [11,12,1,2] for winter wear),
  "reasoning": "2-sentence market logic explaining these parameters. Be VERY CONSERVATIVE with Year 1 numbers."
}}"""

        response = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "system", "content": "You are a senior VC analyst. Respond only with JSON."},
                      {"role": "user", "content": prompt}],
            temperature=0.4,
        )
        content = response.choices[0].message.content.strip()
        if "{" in content and "}" in content:
            start = content.find("{")
            end = content.rfind("}") + 1
            content = content[start:end]
        return json.loads(content)
    except Exception as e:
        print("Estimation Error:", e)
        return {
            "estimated_price": 1500.0, "estimated_demand": 65.0,
            "estimated_competition": 35.0, "suggested_monthly_budget": 50000.0,
            "market_size_annual": 5000.0, "suggested_scenario": "normal",
            "seasonal_peak_months": [10, 11, 12],
            "reasoning": "Fallback to growth-focused base estimates."
        }


@app.route("/speech-to-text", methods=["POST"])
@login_required
def speech_to_text():
    """Backend Voice-to-Text block using Groq Whisper (In-Memory)."""
    if 'audio' not in request.files:
        return jsonify({"error": "No audio data"}), 400
    
    audio_file = request.files['audio']
    if audio_file.filename == '':
        return jsonify({"error": "Empty filename"}), 400

    try:
        # Process in memory to avoid Windows file lock issues
        audio_bytes = audio_file.read()
        buffer = io.BytesIO(audio_bytes)
        buffer.name = "recording.webm" # Extension helps Groq identify format

        # Transcribe with Groq
        transcription = groq_client.audio.transcriptions.create(
            file=buffer,
            model="whisper-large-v3",
            prompt="Accurate transcription of startup concepts, business names, and venture visions for the Indian market.",
            response_format="json",
            language="en",
            temperature=0.0
        )
        
        return jsonify({"text": transcription.text})
    except Exception as e:
        print(f"STT Error: {e}")
        return jsonify({"error": str(e)}), 500

@app.route("/chat", methods=["POST"])
@login_required
def chat():
    """AI Mentor Chat endpoint."""
    user_msg = request.json.get("message", "")
    context = request.json.get("context", "") # Simulation context
    
    try:
        prompt = f"""You are the Launchora AI Mentor, a sophisticated startup advisor.
Context of the current startup simulation:
{context}

User question: {user_msg}

Provide strategic, concise, and high-impact advice. Keep it under 3 sentences unless complex."""

        response = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "system", "content": "You are a senior startup mentor. Be insightful and direct."},
                      {"role": "user", "content": prompt}],
            temperature=0.7,
            max_tokens=300
        )
        reply = response.choices[0].message.content.strip()
        return jsonify({"reply": reply})
    except Exception as e:
        return jsonify({"reply": "I'm processing too much data right now. Let's try again in a moment."})

# ==========================
# 🏠 MAIN ROUTES
# ==========================

@app.route("/")
@login_required
def home():
    return render_template("index.html", user=current_user)

@app.route("/dashboard")
@login_required
def dashboard():
    sims = Simulation.query.filter_by(user_id=current_user.id).order_by(Simulation.created_at.desc()).all()
    return render_template("dashboard.html", user=current_user, simulations=sims)

@app.route("/delete_simulation/<int:sim_id>")
@login_required
def delete_simulation(sim_id):
    sim = Simulation.query.get_or_404(sim_id)
    if sim.user_id != current_user.id:
        flash("Unauthorized action.")
        return redirect(url_for("dashboard"))
    db.session.delete(sim)
    db.session.commit()
    flash("Simulation deleted successfully.")
    return redirect(url_for("dashboard"))

@app.route("/view_simulation/<int:sim_id>")
@login_required
def view_simulation(sim_id):
    sim = Simulation.query.get_or_404(sim_id)
    if sim.user_id != current_user.id:
        flash("Unauthorized action.")
        return redirect(url_for("dashboard"))
    
    params = json.loads(sim.parameters)
    res = json.loads(sim.results)
    
    return render_template("result.html",
        user=current_user,
        product=sim.startup_name, score=sim.score, risk=sim.risk,
        risk_color="green" if sim.score >= 75 else ("yellow" if sim.score >= 55 else ("orange" if sim.score >= 35 else "red")),
        market_fit="Excellent" if sim.score >= 75 else ("Good" if sim.score >= 55 else ("Needs Work" if sim.score >= 35 else "Poor")),
        peak_profit=f"{res['peak_profit']:,.0f}",
        total_revenue=f"{res['total_revenue']:,.0f}",
        profitable_months=res['profitable_months'],
        break_even_month=res['break_even_month'],
        total_profit=f"{res['total_profit']:,.0f}",
        final_profit=f"{res['final_profit']:,.0f}",
        strategy=res['strategy'], simulation_results=res.get('simulation_results', {"balanced": res.get('simulation', [])}),
        scenario=params['scenario'].replace("_", " ").title(),
        chart_b64=res['chart_b64'],
        price=params['price'], demand=params['demand'], 
        competition=params['competition'], budget=params['budget'],
        description=sim.description
    )

@app.route("/analyze", methods=["POST"])
@login_required
def analyze():
    try:
        startup_name = request.form.get("startup_name", "My Startup")
        description = request.form.get("description", "")
        
        # 1. Fetch Real-time Data
        real_time_data = fetch_real_time_data(startup_name, description)

        # Fallback: If web search returns nothing, use AI to generate "Historical Real-time" context
        if not real_time_data:
            fallback_prompt = f"Identify 3 real-world companies or existing products that are most similar to: {description}. Format as JSON list of dictionaries with 'title', 'snippet', and 'link' (use plausible official links or domain search links)."
            try:
                fb_res = groq_client.chat.completions.create(
                    model="llama-3.1-8b-instant",
                    messages=[{"role": "system", "content": "Return only valid JSON list."},
                              {"role": "user", "content": fallback_prompt}],
                    temperature=0.3
                )
                ai_data = json.loads(fb_res.choices[0].message.content.strip())
                if isinstance(ai_data, list):
                    real_time_data = ai_data
            except:
                pass

        # 2. AI Estimates Parameters
        estimates = estimate_product_parameters(startup_name, description, real_time_data)
        
        price = estimates["estimated_price"]
        demand = estimates["estimated_demand"]
        competition = estimates["estimated_competition"]
        budget = estimates["suggested_monthly_budget"]
        scenario = estimates["suggested_scenario"]
        market_size = estimates.get("market_size_annual", 1200)

        # 3. Run Simulation (Multi-Scenario)
        simulation_results = simulate_digital_twin(price, demand, competition, budget, scenario, market_size, real_time_data, estimates)
        
        # Use 'balanced' scenario for primary metrics
        main_sim = simulation_results['balanced']

        chart_b64 = generate_profit_chart(main_sim)

        peak_profit = max(d["profit"] for d in main_sim)
        total_revenue = sum(d["revenue"] for d in main_sim)
        total_profit = sum(d["profit"] for d in main_sim)
        profitable_months = sum(1 for d in main_sim if d["profit"] > 0)
        break_even_month = next((str(d["month"]) for d in main_sim if d["profit"] > 0), "12+")
        final_profit = main_sim[-1]["profit"]

        # Enhanced Investor Scoring (0-100)
        market_potential = (demand * 0.6) + ((100 - competition) * 0.4)
        profit_months_ratio = profitable_months / 12
        roi = total_revenue / (budget * 12 + 100000) 
        finance_score = min(100, (profit_months_ratio * 70) + (min(roi, 5) * 6))
        margin = (price - (price * 0.35)) / price
        margin_score = min(100, margin * 150)
        
        score = round(market_potential * 0.3 + finance_score * 0.4 + margin_score * 0.3, 1)
        score = max(0, min(100, score))

        if score >= 75:
            risk, market_fit, risk_color = "Low Risk (Seed Ready)", "Excellent Fit", "green"
        elif score >= 55:
            risk, market_fit, risk_color = "Medium Risk (Validation Needed)", "Good Fit", "yellow"
        elif score >= 35:
            risk, market_fit, risk_color = "High Risk (Pivot Suggested)", "Needs Work", "orange"
        else:
            risk, market_fit, risk_color = "Critical Risk (Re-architect)", "Poor Fit", "red"

        strategy = generate_ai_strategy(startup_name, description, price, demand, competition, budget, score, risk, main_sim, real_time_data)

        # Save Investor metrics in strategy
        strategy["investor_metrics"] = {
            "market_potential": round(market_potential, 1),
            "financial_health": round(finance_score, 1),
            "unit_economics": round(margin_score, 1),
            "overall_readiness": score
        }

        # 4. Save Simulation
        sim_data = {
            "price": price, "demand": demand, "competition": competition, 
            "budget": budget, "scenario": scenario, "market_size": market_size
        }
        res_data = {
            "peak_profit": peak_profit, "total_revenue": total_revenue,
            "total_profit": total_profit, "profitable_months": profitable_months,
            "break_even_month": break_even_month, "final_profit": final_profit,
            "strategy": strategy, "simulation_results": simulation_results, "chart_b64": chart_b64
        }

        new_sim = Simulation(
            user_id=current_user.id,
            startup_name=startup_name,
            description=description,
            score=score,
            risk=risk,
            parameters=json.dumps(sim_data),
            results=json.dumps(res_data)
        )
        db.session.add(new_sim)
        db.session.commit()

        return render_template("result.html",
            user=current_user,
            product=startup_name, score=score, risk=risk,
            risk_color=risk_color, market_fit=market_fit,
            peak_profit=f"{peak_profit:,.0f}",
            total_revenue=f"{total_revenue:,.0f}",
            profitable_months=profitable_months,
            break_even_month=break_even_month,
            total_profit=f"{total_profit:,.0f}",
            final_profit=f"{final_profit:,.0f}",
            strategy=strategy, simulation_results=simulation_results,
            scenario=scenario.replace("_", " ").title(),
            chart_b64=chart_b64,
            price=price, demand=demand, competition=competition, budget=budget,
            real_time_data=real_time_data[:3],
            estimates=estimates,
            description=description
        )
    except Exception as e:
        print(f"ANALYZE ERROR: {e}")
        flash(f"Simulation engine encountered an error: {str(e)[:100]}. Please try again.")
        return redirect(url_for("home"))




if __name__ == "__main__":
    app.run(debug=True)