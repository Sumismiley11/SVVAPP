import os
import sys
sys.path.append(os.path.dirname(__file__))
from flask import Flask, render_template, request, redirect, session, flash
from models.db_setup import db, User, Assignment, Submission, Course, Enrollment
import os
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta

app = Flask(__name__)
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
db_path = os.path.join(BASE_DIR, 'database.db')

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + db_path
app.config['SECRET_KEY'] = os.urandom(24)

UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'pdf', 'py', 'txt', 'zip', 'docx', 'png', 'jpg'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_MINUTES = 15

db.init_app(app)

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)

with app.app_context():
    db.create_all()
    
    # --- AUTO-CREATE DESIGNATED ADMIN ACCOUNT ---
    if not User.query.filter_by(role='admin').first():
        default_admin = User(
            username='admin', 
            password='admin123', 
            role='admin', 
            kyc_status='Verified'
        )
        db.session.add(default_admin)
        db.session.commit()

    # --- AUTO-CREATE DEFAULT COURSES ---
    if not Course.query.first():
        db.session.add_all([
            Course(name='Mathematics 101', periods_per_week=5),
            Course(name='Physics Fundamentals', periods_per_week=4),
            Course(name='Computer Science Basics', periods_per_week=3)
        ])
        db.session.commit()

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def is_locked_out():
    attempts = session.get('login_attempts', 0)
    lockout_until = session.get('lockout_until')
    if lockout_until:
        lockout_until_dt = datetime.fromisoformat(lockout_until)
        if datetime.utcnow() < lockout_until_dt:
            remaining = int((lockout_until_dt - datetime.utcnow()).total_seconds())
            return True, remaining
        else:
            session.pop('lockout_until', None)
            session['login_attempts'] = 0
    return False, 0

@app.after_request
def add_header(response):
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, post-check=0, pre-check=0, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '-1'
    return response

# ---------------- AUTH ---------------- #

@app.route('/')
def home():
    return redirect('/login')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        if session.get('role') == 'admin': return redirect('/admin')
        return redirect('/student' if session.get('role') == 'student' else '/teacher')

    locked, remaining = is_locked_out()
    if locked:
        mins = remaining // 60
        secs = remaining % 60
        flash(f'Too many failed attempts. Try again in {mins}m {secs}s.', 'error')
        return render_template('login.html', locked=True)

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if not username or not password:
            flash('Both username and password are required.', 'error')
            return render_template('login.html', locked=False)

        user = User.query.filter_by(username=username, password=password).first()

        if user:
            session.clear()
            session['user_id'] = user.id
            session['role'] = user.role
            session['username'] = user.username
            if user.role == 'admin': return redirect('/admin')
            return redirect('/teacher' if user.role == 'teacher' else '/student')

        session['login_attempts'] = session.get('login_attempts', 0) + 1
        attempts_left = MAX_LOGIN_ATTEMPTS - session['login_attempts']

        if session['login_attempts'] >= MAX_LOGIN_ATTEMPTS:
            session['lockout_until'] = (datetime.utcnow() + timedelta(minutes=LOCKOUT_MINUTES)).isoformat()
            session.clear()
            session['lockout_until'] = (datetime.utcnow() + timedelta(minutes=LOCKOUT_MINUTES)).isoformat()
            session['login_attempts'] = MAX_LOGIN_ATTEMPTS
            flash(f'Account locked for {LOCKOUT_MINUTES} minutes.', 'error')
            return render_template('login.html', locked=True)

        flash(f'Invalid login. {attempts_left} attempt(s) remaining.', 'error')

    return render_template('login.html', locked=False)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        role = request.form.get('role', 'student')
        sec_question = request.form.get('security_question', '').strip()
        sec_answer = request.form.get('security_answer', '').strip().lower()

        if not username or not password or not sec_question or not sec_answer:
            flash('All fields are required.', 'error')
            return render_template('register.html')

        if User.query.filter_by(username=username).first():
            flash('Username already taken. Please choose another.', 'error')
            return render_template('register.html')

        user = User(username=username, password=password, role=role, 
                    security_question=sec_question, security_answer=sec_answer)
        db.session.add(user)
        db.session.commit()
        flash('Account created! Please log in.', 'success')
        return redirect('/login')

    return render_template('register.html')

@app.route('/forgot_password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        step = request.form.get('step')
        if step == '1':
            username = request.form.get('username').strip()
            user = User.query.filter_by(username=username).first()
            if user: return render_template('forgot_password.html', step=2, username=username, question=user.security_question)
            flash('Username not found.', 'error')
            return render_template('forgot_password.html', step=1)
        elif step == '2':
            username = request.form.get('username')
            answer = request.form.get('answer').strip().lower()
            new_password = request.form.get('new_password')
            user = User.query.filter_by(username=username).first()
            if user and user.security_answer == answer:
                user.password = new_password
                db.session.commit()
                flash('Password reset successfully.', 'success')
                return redirect('/login')
            else:
                flash('Incorrect security answer.', 'error')
                return render_template('forgot_password.html', step=2, username=username, question=user.security_question)
    return render_template('forgot_password.html', step=1)

@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'success')
    return redirect('/login')

# ---------------- PROFILE MANAGEMENT ---------------- #

@app.route('/profile', methods=['GET', 'POST'])
def profile():
    if 'user_id' not in session: return redirect('/login')
    user = User.query.get(session['user_id'])
    
    if request.method == 'POST':
        name = request.form.get('name')
        address = request.form.get('address')
        dob = request.form.get('dob')
        preferences = request.form.get('preferences')
        current_password = request.form.get('current_password')
        
        if current_password and current_password != user.password:
            flash('Incorrect current password.', 'error')
            return redirect('/profile')

        requires_kyc = False
        if (name != user.name) or (address != user.address) or (dob != user.dob):
            requires_kyc = True
            
        file = request.files.get('id_proof')
        if requires_kyc:
            if not file or file.filename == '':
                flash('ID/Address proof is mandatory for Name, Address, or DoB changes.', 'error')
                return redirect('/profile')
            if file and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(path)
                user.id_proof_path = path
                user.kyc_status = 'In Process' # Explicitly set to In Process

        user.name = name
        user.address = address
        user.dob = dob
        user.preferences = preferences
        db.session.commit()
        
        flash('Profile updated successfully.', 'success')
        return redirect('/profile')
        
    return render_template('profile.html', user=user)

# ---------------- ADMIN MANAGEMENT ---------------- #

@app.route('/admin')
def admin_dashboard():
    if 'user_id' not in session or session.get('role') != 'admin':
        flash('Admin access required.', 'error')
        return redirect('/login')
        
    pending_kyc = User.query.filter_by(kyc_status='In Process').all()
    courses = Course.query.all()
    teachers = User.query.filter_by(role='teacher').all()
    students = User.query.filter_by(role='student').all()
    
    return render_template('admin.html', pending_kyc=pending_kyc, courses=courses, teachers=teachers, students=students)

@app.route('/approve_kyc/<int:user_id>', methods=['POST'])
def approve_kyc(user_id):
    if session.get('role') != 'admin': return redirect('/login')
    user = User.query.get_or_404(user_id)
    user.kyc_status = 'Verified'
    db.session.commit()
    flash(f'KYC Verified for {user.username}', 'success')
    return redirect('/admin')

@app.route('/assign_course', methods=['POST'])
def assign_course():
    if session.get('role') != 'admin': return redirect('/login')
    
    course_id = request.form.get('course_id')
    user_id = request.form.get('user_id')
    action_type = request.form.get('action_type')
    
    course = Course.query.get_or_404(course_id)
    user = User.query.get_or_404(user_id)
    
    if action_type == 'teacher':
        course.teacher_id = user.id
        flash(f'Assigned Teacher {user.username} to {course.name}', 'success')
    elif action_type == 'student':
        existing = Enrollment.query.filter_by(student_id=user.id, course_id=course.id).first()
        if not existing:
            enrollment = Enrollment(student_id=user.id, course_id=course.id)
            db.session.add(enrollment)
            flash(f'Enrolled Student {user.username} in {course.name}', 'success')
        else:
            flash('Student already enrolled in this course.', 'error')
            
    db.session.commit()
    return redirect('/admin')

# ---------------- STUDENT ---------------- #

@app.route('/student')
def student():
    if 'user_id' not in session or session.get('role') != 'student': return redirect('/login')

    assignments = Assignment.query.all()
    submissions = Submission.query.filter_by(student_id=session['user_id']).all()
    submitted_ids = {s.assignment_id for s in submissions}
    
    enrollments = Enrollment.query.filter_by(student_id=session['user_id']).all()
    my_courses = [e.course for e in enrollments]

    return render_template('student.html', assignments=assignments, submissions=submissions, submitted_ids=submitted_ids, my_courses=my_courses)

@app.route('/submit/<int:assignment_id>', methods=['POST'])
def submit(assignment_id):
    if 'user_id' not in session or session.get('role') != 'student': return redirect('/login')
    file = request.files.get('file')
    if not file or file.filename == '':
        flash('Please select a file to upload.', 'error')
        return redirect('/student')
    if not allowed_file(file.filename):
        flash(f'File type not allowed. Allowed: {", ".join(ALLOWED_EXTENSIONS)}', 'error')
        return redirect('/student')
    filename = secure_filename(file.filename)
    path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(path)
    submission = Submission(student_id=session['user_id'], assignment_id=assignment_id, file_path=path, marks=None)
    db.session.add(submission)
    db.session.commit()
    flash('Submission uploaded successfully!', 'success')
    return redirect('/student')

# ---------------- TEACHER ---------------- #

@app.route('/teacher')
def teacher():
    if 'user_id' not in session or session.get('role') != 'teacher': return redirect('/login')

    assignments = Assignment.query.all()
    total_subs = Submission.query.count()
    
    my_courses = Course.query.filter_by(teacher_id=session['user_id']).all()
    
    return render_template('teacher.html', assignments=assignments, total_subs=total_subs, my_courses=my_courses)

@app.route('/create_assignment', methods=['POST'])
def create_assignment():
    if 'user_id' not in session or session.get('role') != 'teacher': return redirect('/login')
    title = request.form.get('title', '').strip()
    desc = request.form.get('description', '').strip()
    if not title:
        flash('Assignment title is required.', 'error')
        return redirect('/teacher')
    assignment = Assignment(title=title, description=desc)
    db.session.add(assignment)
    db.session.commit()
    flash('Assignment created successfully!', 'success')
    return redirect('/teacher')

@app.route('/submissions/<int:assignment_id>')
def submissions(assignment_id):
    if 'user_id' not in session or session.get('role') != 'teacher': return redirect('/login')
    assignment = Assignment.query.get_or_404(assignment_id)
    subs = Submission.query.filter_by(assignment_id=assignment_id).all()
    return render_template('submissions.html', submissions=subs, assignment=assignment)

@app.route('/grade/<int:id>', methods=['POST'])
def grade(id):
    if 'user_id' not in session or session.get('role') != 'teacher': return redirect('/login')
    sub = Submission.query.get_or_404(id)
    try:
        marks_input = request.form.get('marks', '')
        if marks_input == '': raise ValueError
        marks = int(marks_input)
        if marks < 0 or marks > 100: raise ValueError
        sub.marks = marks
        db.session.commit()
        flash('Marks updated.', 'success')
    except ValueError:
        flash('Marks must be a valid number between 0 and 100.', 'error')
    return redirect(f'/submissions/{sub.assignment_id}')

@app.route('/delete_assignment/<int:id>', methods=['POST'])
def delete_assignment(id):
    if 'user_id' not in session or session.get('role') != 'teacher': return redirect('/login')
    assignment = Assignment.query.get_or_404(id)
    Submission.query.filter_by(assignment_id=id).delete()
    db.session.delete(assignment)
    db.session.commit()
    flash('Assignment deleted.', 'success')
    return redirect('/teacher')

if __name__ == '__main__':
    app.run(debug=True)
