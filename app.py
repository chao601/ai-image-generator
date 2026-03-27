import os
import requests
from datetime import datetime, timedelta
from functools import wraps
import hashlib
import json
import time

from flask import Flask, render_template, request, jsonify, session, redirect, url_for, send_from_directory
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, ForeignKey, Boolean, Float
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "dev-secret-key-change-in-production")
app.wsgi_app = ProxyFix(app.wsgi_app)

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///ai_image.db")
engine = create_engine(DATABASE_URL, echo=False)
Base = declarative_base()
Session = sessionmaker(bind=engine)

API_KEY = os.getenv("IMAGE_API_KEY", "")
API_URL = "https://api.openai.com/v1/images/generations"

SITE_NAME = os.getenv("SITE_NAME", "AI 图像生成器")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(80), unique=True, nullable=False)
    password_hash = Column(String(256), nullable=False)
    email = Column(String(120), default="")
    is_admin = Column(Boolean, default=False)
    is_vip = Column(Boolean, default=False)
    vip_expire = Column(DateTime, nullable=True)
    balance = Column(Float, default=100.0)
    total_credits = Column(Integer, default=100)
    used_credits = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    images = relationship("ImageRecord", back_populates="user", cascade="all, delete-orphan")
    payments = relationship("Payment", back_populates="user", cascade="all, delete-orphan")
    api_logs = relationship("APILog", back_populates="user", cascade="all, delete-orphan")

class ImageRecord(Base):
    __tablename__ = "image_records"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    prompt = Column(Text, nullable=False)
    image_url = Column(String(500), nullable=False)
    size = Column(String(20), default="1024x1024")
    style = Column(String(50), default="natural")
    credits_used = Column(Integer, default=1)
    created_at = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="images")

class Payment(Base):
    __tablename__ = "payments"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    package_id = Column(String(50), nullable=False)
    package_name = Column(String(100), nullable=False)
    amount = Column(Float, nullable=False)
    credits = Column(Integer, nullable=False)
    status = Column(String(20), default="pending")
    transaction_id = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="payments")

class APILog(Base):
    __tablename__ = "api_logs"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    endpoint = Column(String(200), nullable=False)
    method = Column(String(10), nullable=False)
    status_code = Column(Integer, default=200)
    response_time = Column(Float, default=0.0)
    ip_address = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="api_logs")

class SystemStats(Base):
    __tablename__ = "system_stats"
    id = Column(Integer, primary_key=True)
    date = Column(DateTime, default=datetime.utcnow)
    total_requests = Column(Integer, default=0)
    success_requests = Column(Integer, default=0)
    failed_requests = Column(Integer, default=0)
    total_credits_used = Column(Integer, default=0)
    total_users = Column(Integer, default=0)
    total_images = Column(Integer, default=0)
    avg_response_time = Column(Float, default=0.0)

class SiteSettings(Base):
    __tablename__ = "site_settings"
    id = Column(Integer, primary_key=True)
    key = Column(String(100), unique=True, nullable=False)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow)

Base.metadata.create_all(engine)

PACKAGES = {
    "free": {"name": "免费套餐", "credits": 100, "amount": 0, "description": "新手试用"},
    "basic": {"name": "基础套餐", "credits": 500, "amount": 9.9, "description": "日常使用"},
    "pro": {"name": "专业套餐", "credits": 1500, "amount": 29.9, "description": "专业创作"},
    "enterprise": {"name": "企业套餐", "credits": 5000, "amount": 99.9, "description": "大规模使用"}
}

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"error": "请先登录"}), 401
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session or not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return decorated_function

def track_api_call(endpoint, method, status_code, response_time, ip):
    db = Session()
    try:
        log = APILog(endpoint=endpoint, method=method, status_code=status_code, 
                     response_time=response_time, ip_address=ip, user_id=session.get("user_id"))
        db.add(log)
        db.commit()
    finally:
        db.close()

@app.route("/")
def index():
    logged_in = "user_id" in session
    username = session.get("username", "")
    is_admin = session.get("is_admin", False)
    return render_template("index.html", logged_in=logged_in, username=username, is_admin=is_admin, packages=PACKAGES)

@app.route("/gallery")
@login_required
def gallery():
    db = Session()
    try:
        user = db.query(User).filter_by(id=session["user_id"]).first()
        images = db.query(ImageRecord).filter_by(user_id=session["user_id"]).order_by(ImageRecord.created_at.desc()).all()
        return render_template("gallery.html", images=images, user=user)
    finally:
        db.close()

@app.route("/pricing")
def pricing():
    return render_template("pricing.html", packages=PACKAGES, logged_in="user_id" in session)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("auth.html", mode="register")
    
    data = request.json
    username = data.get("username", "").strip()
    password = data.get("password", "")
    email = data.get("email", "").strip()
    
    if not username or not password:
        return jsonify({"error": "用户名和密码不能为空"}), 400
    
    if len(username) < 3 or len(password) < 6:
        return jsonify({"error": "用户名至少3位，密码至少6位"}), 400
    
    db = Session()
    try:
        existing = db.query(User).filter_by(username=username).first()
        if existing:
            return jsonify({"error": "用户名已存在"}), 400
        
        password_hash = generate_password_hash(password)
        user = User(username=username, password_hash=password_hash, email=email)
        db.add(user)
        db.commit()
        
        session["user_id"] = user.id
        session["username"] = user.username
        session["is_admin"] = user.is_admin
        return jsonify({"success": True})
    finally:
        db.close()

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("auth.html", mode="login")
    
    data = request.json
    username = data.get("username", "").strip()
    password = data.get("password", "")
    
    db = Session()
    try:
        user = db.query(User).filter_by(username=username).first()
        if not user or not check_password_hash(str(user.password_hash), password):
            return jsonify({"error": "用户名或密码错误"}), 401
        
        session["user_id"] = user.id
        session["username"] = user.username
        session["is_admin"] = user.is_admin
        return jsonify({"success": True})
    finally:
        db.close()

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/api/credits")
@login_required
def get_credits():
    db = Session()
    try:
        user = db.query(User).filter_by(id=session["user_id"]).first()
        return jsonify({
            "balance": user.balance,
            "total_credits": user.total_credits,
            "used_credits": user.used_credits,
            "is_vip": user.is_vip,
            "vip_expire": user.vip_expire.strftime("%Y-%m-%d") if user.vip_expire else None
        })
    finally:
        db.close()

@app.route("/generate", methods=["POST"])
def generate():
    start_time = time.time()
    ip = request.remote_addr
    
    if "user_id" not in session:
        track_api_call("/generate", "POST", 401, time.time() - start_time, ip)
        return jsonify({"error": "请先登录"}), 401
    
    data = request.json
    prompt = data.get("prompt", "")
    size = data.get("size", "1024x1024")
    style = data.get("style", "natural")
    
    if not prompt:
        track_api_call("/generate", "POST", 400, time.time() - start_time, ip)
        return jsonify({"error": "请输入描述"}), 400
    
    credits_cost = 1
    if size == "1792x1024":
        credits_cost = 2
    
    db = Session()
    try:
        user = db.query(User).filter_by(id=session["user_id"]).first()
        remaining = user.total_credits - user.used_credits
        
        if remaining < credits_cost:
            track_api_call("/generate", "POST", 402, time.time() - start_time, ip)
            return jsonify({"error": f"额度不足，需要 {credits_cost} 点，当前剩余 {remaining} 点"}), 402
        
        if not API_KEY:
            track_api_call("/generate", "POST", 500, time.time() - start_time, ip)
            return jsonify({"error": "请配置 API_KEY"}), 500
        
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}"
        }
        
        payload = {
            "prompt": prompt,
            "n": 1,
            "size": size,
            "style": style
        }
        
        response = requests.post(API_URL, headers=headers, json=payload, timeout=120)
        result = response.json()
        
        if "data" in result and len(result["data"]) > 0:
            image_url = result["data"][0]["url"]
            
            user.used_credits += credits_cost
            record = ImageRecord(
                user_id=user.id,
                prompt=prompt,
                image_url=image_url,
                size=size,
                style=style,
                credits_used=credits_cost
            )
            db.add(record)
            db.commit()
            
            track_api_call("/generate", "POST", 200, time.time() - start_time, ip)
            return jsonify({
                "success": True,
                "image_url": image_url,
                "record_id": record.id,
                "credits_used": credits_cost,
                "remaining": user.total_credits - user.used_credits
            })
        else:
            error_msg = result.get("error", {}).get("message", "生成失败")
            track_api_call("/generate", "POST", 500, time.time() - start_time, ip)
            return jsonify({"error": error_msg}), 500
    except Exception as e:
        track_api_call("/generate", "POST", 500, time.time() - start_time, ip)
        return jsonify({"error": str(e)}), 500
    finally:
        db.close()

@app.route("/history")
@login_required
def history():
    db = Session()
    try:
        images = db.query(ImageRecord).filter_by(user_id=session["user_id"]).order_by(ImageRecord.created_at.desc()).limit(50).all()
        return jsonify([{
            "id": img.id,
            "prompt": img.prompt,
            "image_url": img.image_url,
            "size": img.size,
            "style": img.style,
            "credits_used": img.credits_used,
            "created_at": img.created_at.strftime("%Y-%m-%d %H:%M")
        } for img in images])
    finally:
        db.close()

@app.route("/delete/<int:image_id>", methods=["DELETE"])
@login_required
def delete_image(image_id):
    db = Session()
    try:
        image = db.query(ImageRecord).filter_by(id=image_id, user_id=session["user_id"]).first()
        if image:
            db.delete(image)
            db.commit()
            return jsonify({"success": True})
        return jsonify({"error": "图片不存在"}), 404
    finally:
        db.close()

@app.route("/purchase", methods=["POST"])
@login_required
def purchase():
    data = request.json
    package_id = data.get("package_id", "")
    
    if package_id not in PACKAGES:
        return jsonify({"error": "套餐不存在"}), 400
    
    package = PACKAGES[package_id]
    if package["amount"] == 0:
        return jsonify({"error": "免费套餐已激活"}), 400
    
    db = Session()
    try:
        user = db.query(User).filter_by(id=session["user_id"]).first()
        
        payment = Payment(
            user_id=user.id,
            package_id=package_id,
            package_name=package["name"],
            amount=package["amount"],
            credits=package["credits"],
            status="completed",
            transaction_id=f"txn_{int(time.time())}_{user.id}"
        )
        
        user.total_credits += package["credits"]
        db.add(payment)
        db.commit()
        
        return jsonify({
            "success": True,
            "message": f"购买成功，获得 {package['credits']} 额度",
            "total_credits": user.total_credits,
            "used_credits": user.used_credits
        })
    finally:
        db.close()

@app.route("/admin/login")
def admin_login_page():
    return render_template("admin_login.html")

@app.route("/admin/auth", methods=["POST"])
def admin_auth():
    data = request.json
    username = data.get("username", "")
    password = data.get("password", "")
    
    if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
        session["admin_logged"] = True
        session["admin_username"] = username
        return jsonify({"success": True})
    
    return jsonify({"error": "管理员账号或密码错误"}), 401

@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login_page"))

@app.route("/admin")
def admin_dashboard():
    if not session.get("admin_logged"):
        return redirect(url_for("admin_login_page"))
    
    db = Session()
    try:
        total_users = db.query(User).count()
        total_images = db.query(ImageRecord).count()
        total_requests = db.query(APILog).count()
        
        today = datetime.now().date()
        today_requests = db.query(APILog).filter(
            db.func.date(APILog.created_at) == today
        ).count()
        
        today_images = db.query(ImageRecord).filter(
            db.func.date(ImageRecord.created_at) == today
        ).count()
        
        recent_logs = db.query(APILog).order_by(APILog.created_at.desc()).limit(20).all()
        
        top_users = db.query(User).order_by(User.used_credits.desc()).limit(10).all()
        
        return render_template("admin_dashboard.html", 
                             total_users=total_users,
                             total_images=total_images,
                             total_requests=total_requests,
                             today_requests=today_requests,
                             today_images=today_images,
                             recent_logs=recent_logs,
                             top_users=top_users)
    finally:
        db.close()

@app.route("/admin/users")
def admin_users():
    if not session.get("admin_logged"):
        return redirect(url_for("admin_login_page"))
    
    db = Session()
    try:
        users = db.query(User).order_by(User.created_at.desc()).all()
        return render_template("admin_users.html", users=users)
    finally:
        db.close()

@app.route("/admin/api-logs")
def admin_api_logs():
    if not session.get("admin_logged"):
        return redirect(url_for("admin_login_page"))
    
    db = Session()
    try:
        logs = db.query(APILog).order_by(APILog.created_at.desc()).limit(100).all()
        return render_template("admin_logs.html", logs=logs)
    finally:
        db.close()

@app.route("/admin/images")
def admin_images():
    if not session.get("admin_logged"):
        return redirect(url_for("admin_login_page"))
    
    db = Session()
    try:
        images = db.query(ImageRecord, User).join(User).order_by(ImageRecord.created_at.desc()).limit(100).all()
        return render_template("admin_images.html", images=images)
    finally:
        db.close()

@app.route("/admin/user/<int:user_id>/action", methods=["POST"])
def admin_user_action(user_id):
    if not session.get("admin_logged"):
        return jsonify({"error": "未授权"}), 401
    
    data = request.json
    action = data.get("action", "")
    
    db = Session()
    try:
        user = db.query(User).filter_by(id=user_id).first()
        if not user:
            return jsonify({"error": "用户不存在"}), 404
        
        if action == "add_credits":
            amount = int(data.get("amount", 0))
            user.total_credits += amount
            db.commit()
            return jsonify({"success": True, "message": f"已添加 {amount} 额度"})
        
        elif action == "set_vip":
            days = int(data.get("days", 30))
            user.is_vip = True
            user.vip_expire = datetime.now() + timedelta(days=days)
            db.commit()
            return jsonify({"success": True, "message": f"已设置 VIP {days} 天"})
        
        elif action == "toggle_admin":
            user.is_admin = not user.is_admin
            db.commit()
            return jsonify({"success": True, "message": f"管理员状态已切换"})
        
        elif action == "delete":
            db.delete(user)
            db.commit()
            return jsonify({"success": True, "message": "用户已删除"})
        
        return jsonify({"error": "未知操作"}), 400
    finally:
        db.close()

@app.route("/admin/stats")
def admin_stats():
    if not session.get("admin_logged"):
        return jsonify({"error": "未授权"}), 401
    
    db = Session()
    try:
        today = datetime.now().date()
        
        stats = {
            "total_users": db.query(User).count(),
            "total_images": db.query(ImageRecord).count(),
            "total_requests": db.query(APILog).count(),
            "today_requests": db.query(APILog).filter(db.func.date(APILog.created_at) == today).count(),
            "today_images": db.query(ImageRecord).filter(db.func.date(ImageRecord.created_at) == today).count(),
            "vip_users": db.query(User).filter_by(is_vip=True).count(),
            "avg_response_time": db.query(db.func.avg(APILog.response_time)).scalar() or 0
        }
        
        last_7_days = []
        for i in range(7):
            day = today - timedelta(days=i)
            day_stats = {
                "date": day.strftime("%Y-%m-%d"),
                "requests": db.query(APILog).filter(db.func.date(APILog.created_at) == day).count(),
                "images": db.query(ImageRecord).filter(db.func.date(ImageRecord.created_at) == day).count()
            }
            last_7_days.append(day_stats)
        
        stats["last_7_days"] = last_7_days
        
        return jsonify(stats)
    finally:
        db.close()

@app.route("/favicon.ico")
def favicon():
    return send_from_directory("static", "favicon.ico")

if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=5000)
