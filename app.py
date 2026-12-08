from flask import Flask
from flask_login import LoginManager
import os
from dotenv import load_dotenv

# Load local secrets before importing Config, which reads environment variables.
load_dotenv()

from config import Config
from models import db, User
from routes import main
from datetime import datetime

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    print(
    "STILL USING PLACEHOLDER:",
    app.config["GOOGLE_MAPS_API_KEY"] == "YOUR_GOOGLE_MAPS_API_KEY"
)

    # Ensure upload folder exists
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    db.init_app(app)

    login_manager = LoginManager()
    login_manager.login_view = 'main.login'
    login_manager.login_message = 'Please login to access this page.'
    login_manager.login_message_category = 'warning'
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return User.objects(id=int(user_id)).first()
        except (TypeError, ValueError):
            return None

    app.register_blueprint(main)

    # Jinja2 globals
    @app.context_processor
    def inject_globals():
        from flask_login import current_user
        from models import Notification
        unread = 0
        if current_user.is_authenticated:
            unread = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
        return dict(now=datetime.utcnow(), unread_count=unread)

    with app.app_context():
        db.create_all()
        seed_data()

    return app

def seed_data():
    from models import User, TouristPlace, DangerZone

    # Admin
    if not User.query.filter_by(email='admin@tourism.gov.in').first():
        admin = User(name='Admin Officer', email='admin@tourism.gov.in',
                     phone='9800000001', role='admin', is_active_user=True)
        admin.set_password('Admin@123')
        db.session.add(admin)

    # Demo tourist
    if not User.query.filter_by(email='tourist@demo.com').first():
        t = User(name='Ravi Kumar', email='tourist@demo.com',
                 phone='9800000002', role='tourist', is_active_user=True)
        t.set_password('Tourist@123')
        db.session.add(t)

    # Tourist places
    if TouristPlace.query.count() == 0:
        places = [
            TouristPlace(name='Taj Mahal', description='One of the Seven Wonders of the World, built by Mughal Emperor Shah Jahan.',
                         category='Heritage', address='Dharmapuri, Forest Colony, Tajganj, Agra, UP 282001',
                         latitude=27.1751, longitude=78.0421, safety_score=92.0,
                         entry_fee='₹50 (Indians), ₹1100 (Foreigners)', timing='Sunrise to Sunset (Closed Fri)'),
            TouristPlace(name='Gateway of India', description='Iconic arch monument built during the British Raj in Mumbai.',
                         category='Monument', address='Apollo Bandar, Colaba, Mumbai, MH 400001',
                         latitude=18.9220, longitude=72.8347, safety_score=88.0,
                         entry_fee='Free', timing='24 Hours'),
            TouristPlace(name='Jaipur City Palace', description='A complex of courtyards, gardens and buildings in the heart of Jaipur.',
                         category='Heritage', address='Tulsi Marg, Gangori Bazaar, Jaipur, RJ 302002',
                         latitude=26.9258, longitude=75.8237, safety_score=90.0,
                         entry_fee='₹200', timing='9:30 AM – 5:00 PM'),
            TouristPlace(name='Goa Beaches', description='Famous beaches with golden sand and vibrant nightlife.',
                         category='Beach', address='Calangute, North Goa, Goa 403516',
                         latitude=15.5493, longitude=73.7523, safety_score=75.0,
                         entry_fee='Free', timing='24 Hours'),
            TouristPlace(name='Kerala Backwaters', description='Network of lagoons and lakes lying parallel to the Arabian Sea coast.',
                         category='Nature', address='Alleppey, Kerala 688001',
                         latitude=9.4981, longitude=76.3388, safety_score=85.0,
                         entry_fee='Varies', timing='All Day'),
            TouristPlace(name='Mysore Palace', description='Historical palace and royal residence, one of the largest palaces in India.',
                         category='Heritage', address='Sayyaji Rao Rd, Agrahara, Mysuru, KA 570001',
                         latitude=12.3052, longitude=76.6552, safety_score=91.0,
                         entry_fee='₹70', timing='10:00 AM – 5:30 PM'),
            TouristPlace(name='Varanasi Ghats', description='Ancient city on the banks of the Ganges, one of the oldest living cities in the world.',
                         category='Spiritual', address='Varanasi, Uttar Pradesh 221001',
                         latitude=25.3176, longitude=82.9739, safety_score=72.0,
                         entry_fee='Free', timing='24 Hours'),
            TouristPlace(name='Qutub Minar', description='UNESCO World Heritage Site, the tallest brick minaret in the world.',
                         category='Heritage', address='Mehrauli, New Delhi 110030',
                         latitude=28.5244, longitude=77.1855, safety_score=89.0,
                         entry_fee='₹35 (Indians), ₹550 (Foreigners)', timing='7:00 AM – 5:00 PM'),
        ]
        db.session.add_all(places)

    # Danger zones
    if DangerZone.query.count() == 0:
        zones = [
            DangerZone(name='High Crime Area - Zone A', description='High theft and scam reports in this area.',
                       latitude=28.6139, longitude=77.2090, radius=800, risk_level='high'),
            DangerZone(name='Flood Prone Area', description='Area prone to flooding during monsoon season.',
                       latitude=19.0760, longitude=72.8777, radius=1200, risk_level='medium'),
            DangerZone(name='Restricted Forest Zone', description='Restricted wildlife area. Do not enter.',
                       latitude=15.4909, longitude=73.8278, radius=2000, risk_level='high'),
        ]
        db.session.add_all(zones)

    db.session.commit()


app = create_app()

if __name__ == '__main__':
    print("=" * 60)
    print("  Smart Tourist Safety Monitoring System")
    print("  SIH 2025")
    print("=" * 60)
    print("  URL: http://127.0.0.1:5000")
    print("  Admin: admin@tourism.gov.in / Admin@123")
    print("  Tourist: tourist@demo.com / Tourist@123")
    print("=" * 60)
    app.run(debug=True, host='0.0.0.0', port=5000)
