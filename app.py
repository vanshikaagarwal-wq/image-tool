from flask import Flask, render_template, request, send_file, send_from_directory, jsonify, session
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from flask_sqlalchemy import SQLAlchemy
from PIL import Image, ImageFilter, ImageOps, ImageDraw, ImageFont, ImageEnhance
import os
import mimetypes
import uuid
from datetime import datetime

app = Flask(__name__)
app.config['SECRET_KEY'] = 'super-secret-key-123'  # Replace in production
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///database.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

UPLOAD_FOLDER = "uploads"
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'bmp'}

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

# --- Models ---
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    identifier = db.Column(db.String(100), unique=True, nullable=False) # Email or Phone
    password = db.Column(db.String(255), nullable=False)

    def __init__(self, name, identifier, password):
        self.name = name
        self.identifier = identifier
        self.password = password

class ImageRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    processed_filename = db.Column(db.String(255), nullable=False)
    filter_applied = db.Column(db.String(50), nullable=False)
    target_format = db.Column(db.String(20), nullable=False)
    original_size = db.Column(db.Integer, nullable=True)
    processed_size = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __init__(self, user_id, original_filename, processed_filename, filter_applied, target_format, original_size, processed_size):
        self.user_id = user_id
        self.original_filename = original_filename
        self.processed_filename = processed_filename
        self.filter_applied = filter_applied
        self.target_format = target_format
        self.original_size = original_size
        self.processed_size = processed_size

with app.app_context():
    db.create_all()

# --- Helpers ---
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# --- Routes ---
@app.after_request
def after_request(response):
    response.headers.add('Access-Control-Allow-Origin', 'http://127.0.0.1:5000')
    response.headers.add('Access-Control-Allow-Headers', 'Content-Type,Authorization')
    response.headers.add('Access-Control-Allow-Methods', 'GET,PUT,POST,DELETE,OPTIONS')
    response.headers.add('Access-Control-Allow-Credentials', 'true')
    return response

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/uploads/<path:filename>")
def serve_uploads(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

# --- Auth API ---
@app.route("/api/auth/status", methods=["GET"])
def auth_status():
    if 'user_id' in session:
        user = User.query.get(session['user_id'])
        if user:
            return jsonify({'logged_in': True, 'user': {'name': user.name, 'identifier': user.identifier}})
    return jsonify({'logged_in': False})

@app.route("/api/auth/signup", methods=["POST"])
def signup():
    data = request.json
    name = data.get('name')
    identifier = data.get('identifier')
    password = data.get('password')
    
    if not name or not identifier or not password:
        return jsonify({'error': 'All fields are required.'}), 400
        
    existing_user = User.query.filter_by(identifier=identifier).first()
    if existing_user:
        return jsonify({'error': 'Email or phone already registered.'}), 400
        
    hashed_password = generate_password_hash(password)
    new_user = User(name=name, identifier=identifier, password=hashed_password)
    db.session.add(new_user)
    db.session.commit()
    
    session['user_id'] = new_user.id
    return jsonify({'success': True, 'message': 'Account created successfully!'})

@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.json
    identifier = data.get('identifier')
    password = data.get('password')
    
    user = User.query.filter_by(identifier=identifier).first()
    if user and check_password_hash(user.password, password):
        session['user_id'] = user.id
        return jsonify({'success': True, 'message': 'Logged in successfully!'})
    
    return jsonify({'error': 'Invalid credentials.'}), 401

@app.route("/api/auth/logout", methods=["POST"])
def logout():
    session.pop('user_id', None)
    return jsonify({'success': True})

@app.route("/api/auth/reset-password", methods=["POST"])
def reset_password():
    data = request.json
    identifier = data.get('identifier')
    new_password = data.get('password')
    
    if not identifier or not new_password:
        return jsonify({'error': 'Identifier and new password required.'}), 400
        
    user = User.query.filter_by(identifier=identifier).first()
    if not user:
        return jsonify({'error': 'No account found with that email or phone.'}), 404
        
    user.password = generate_password_hash(new_password)
    db.session.commit()
    
    return jsonify({'success': True, 'message': 'Password reset successfully!'})

# --- Image API ---
@app.route("/upload", methods=["POST", "OPTIONS"])
def upload():
    if request.method == "OPTIONS":
        return jsonify({}), 200

    if 'user_id' not in session:
        return jsonify({'error': 'You must be logged in to process images.'}), 401

    if 'image' not in request.files:
        return jsonify({'error': 'No image file part provided.'}), 400
    
    file = request.files['image']
    filter_type = request.form.get('filter', 'grayscale')
    
    if file.filename == '':
        return jsonify({'error': 'No selected file.'}), 400
        
    if file and allowed_file(file.filename):
        # Generate a unique filename using UUID to handle concurrent users safely
        ext = file.filename.rsplit('.', 1)[1].lower()
        unique_id = str(uuid.uuid4())
        filename = f"{unique_id}.{ext}"
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        
        try:
            file.save(filepath)
            original_size = os.path.getsize(filepath)
            
            with Image.open(filepath) as img:
                requested_format = request.form.get('target_format', 'ORIGINAL').upper()
                if requested_format == 'ORIGINAL' or requested_format == '':
                    target_format = img.format if img.format else 'JPEG'
                else:
                    target_format = requested_format
                    
                if target_format not in ['JPEG', 'PNG', 'BMP', 'WEBP', 'GIF']:
                     target_format = 'JPEG'
                     
                if target_format == 'JPEG' and img.mode in ('RGBA', 'LA', 'P'):
                    img = img.convert('RGB')
                
                if filter_type == 'grayscale':
                    processed_img = ImageOps.grayscale(img)
                elif filter_type == 'blur':
                    processed_img = img.filter(ImageFilter.GaussianBlur(5))
                elif filter_type == 'invert':
                    if img.mode == 'RGBA':
                        r,g,b,a = img.split()
                        rgb_image = Image.merge('RGB', (r,g,b))
                        inverted = ImageOps.invert(rgb_image)
                        r2,g2,b2 = inverted.split()
                        processed_img = Image.merge('RGBA', (r2,g2,b2,a))
                    else:
                        processed_img = ImageOps.invert(img.convert('RGB'))
                elif filter_type == 'contour':
                    processed_img = img.convert('RGB').filter(ImageFilter.CONTOUR)
                elif filter_type == 'compress':
                    processed_img = img # we handle compression in save()
                elif filter_type == 'signature':
                    processed_img = img.copy()
                    if processed_img.mode not in ('RGB', 'RGBA'):
                        processed_img = processed_img.convert('RGBA')
                    try:
                        draw = ImageDraw.Draw(processed_img)
                        sig_text = request.form.get('signature_text', 'Signed with Cloud Image Hub')
                        font = ImageFont.load_default()
                        text_bbox = draw.textbbox((0,0), sig_text, font=font)
                        text_w = text_bbox[2] - text_bbox[0]
                        text_h = text_bbox[3] - text_bbox[1]
                        width, height = processed_img.size
                        margin = 20
                        x = width - text_w - margin
                        y = height - text_h - margin
                        
                        draw.rectangle([x-5, y-5, x+text_w+5, y+text_h+5], fill=(0,0,0,160))
                        draw.text((x, y), sig_text, font=font, fill=(255, 255, 255, 255))
                    except Exception as e:
                        pass
                elif filter_type == 'portrait':
                    enhancer = ImageEnhance.Color(img)
                    colored = enhancer.enhance(1.2)
                    brightener = ImageEnhance.Brightness(colored)
                    bright = brightener.enhance(1.05)
                    sharpness = ImageEnhance.Sharpness(bright)
                    processed_img = sharpness.enhance(1.3)
                elif filter_type == 'resize':
                    try:
                        w = int(request.form.get('width', 0))
                        h = int(request.form.get('height', 0))
                        if w > 0 and h > 0:
                            processed_img = img.resize((w, h), Image.Resampling.LANCZOS)
                        else:
                            processed_img = img
                    except Exception:
                        processed_img = img
                else: 
                    processed_img = img
                
                processed_filename = f"processed_{filter_type}_{filename}"
                processed_path = os.path.join(UPLOAD_FOLDER, processed_filename)
                
                if filter_type == 'compress' and target_format == 'JPEG':
                    processed_img.save(processed_path, format=target_format, quality=15, optimize=True)
                elif filter_type == 'compress' and target_format == 'PNG':
                    processed_img.save(processed_path, format=target_format, optimize=True)
                else:
                    processed_img.save(processed_path, format=target_format)
            
            if 'application/json' in request.headers.get('Accept', ''):
                processed_size = os.path.getsize(processed_path)
                url = f"/uploads/{processed_filename}"
                
                record = ImageRecord(
                    user_id=session['user_id'],
                    original_filename=filename,
                    processed_filename=processed_filename,
                    filter_applied=filter_type,
                    target_format=target_format,
                    original_size=original_size,
                    processed_size=processed_size
                )
                db.session.add(record)
                db.session.commit()
                
                return jsonify({
                    'success': True, 
                    'url': url, 
                    'filename': processed_filename,
                    'original_size': original_size,
                    'processed_size': processed_size,
                    'format': target_format
                })

            mimetype, _ = mimetypes.guess_type(processed_path)
            if not mimetype:
                mimetype = f"image/{target_format.lower()}"

            return send_file(processed_path, mimetype=mimetype)
            
        except IOError as e:
             return jsonify({'error': f'Image format not supported or corrupt file: {str(e)}'}), 400
        except ValueError as e:
             return jsonify({'error': f'Image transformation error: {str(e)}'}), 400
        except Exception as e:
             return jsonify({'error': str(e)}), 500
            
    return jsonify({'error': 'Invalid file type. Only standard images are allowed.'}), 400

@app.route("/api/history", methods=["GET"])
def get_history():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    
    records = ImageRecord.query.filter_by(user_id=session['user_id']).order_by(ImageRecord.created_at.desc()).all()
    history = []
    for r in records:
        history.append({
            'id': r.id,
            'original_filename': r.original_filename,
            'processed_url': f"/uploads/{r.processed_filename}",
            'filter_applied': r.filter_applied,
            'target_format': r.target_format,
            'original_size': r.original_size,
            'processed_size': r.processed_size,
            'date': r.created_at.strftime("%Y-%m-%d %H:%M")
        })
    return jsonify({'success': True, 'history': history})

if __name__ == "__main__":
    app.run(debug=True)