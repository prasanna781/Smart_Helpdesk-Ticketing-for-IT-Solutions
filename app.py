from flask import Flask, render_template, request, redirect, jsonify, session, make_response
import sqlite3
import os
import smtplib
from email.message import EmailMessage
import requests
import json
import time

app = Flask(__name__)
app.secret_key = os.environ.get('FLASK_SECRET', 'dev-secret')

# Initialize OpenAI client only when an API key is configured.
api_key = os.environ.get('OPENAI_API_KEY')
if api_key:
    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
    except ModuleNotFoundError:
        client = None
        print('WARNING: openai package is not installed. GenAI features will be disabled. Install it with pip install openai')
    except Exception as e:
        client = None
        print(f'WARNING: Could not initialize OpenAI client: {e}')
else:
    client = None
    print('WARNING: OPENAI_API_KEY environment variable not set. GenAI features will be disabled.')

# ---------- DATABASE ----------
def get_db():
    return sqlite3.connect("database.db")

def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS tickets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        issue TEXT,
        category TEXT,
        priority TEXT,
        status TEXT,
        department TEXT,
        assignee TEXT,
        assignee_email TEXT,
        customer_email TEXT,
        customer_phone TEXT,
        language TEXT
        ,feedback_text TEXT,
        feedback_rating INTEGER
    )
    """)
    conn.commit()

    # Ensure migration: add columns if older DB exists without them
    cur.execute("PRAGMA table_info(tickets)")
    cols = [row[1] for row in cur.fetchall()]
    if 'department' not in cols:
        cur.execute("ALTER TABLE tickets ADD COLUMN department TEXT")
    if 'assignee' not in cols:
        cur.execute("ALTER TABLE tickets ADD COLUMN assignee TEXT")
    if 'assignee_email' not in cols:
        cur.execute("ALTER TABLE tickets ADD COLUMN assignee_email TEXT")
    if 'customer_email' not in cols:
        cur.execute("ALTER TABLE tickets ADD COLUMN customer_email TEXT")
    if 'customer_phone' not in cols:
        cur.execute("ALTER TABLE tickets ADD COLUMN customer_phone TEXT")
    if 'language' not in cols:
        cur.execute("ALTER TABLE tickets ADD COLUMN language TEXT")
    if 'feedback_text' not in cols:
        cur.execute("ALTER TABLE tickets ADD COLUMN feedback_text TEXT")
    if 'feedback_rating' not in cols:
        cur.execute("ALTER TABLE tickets ADD COLUMN feedback_rating INTEGER")

    conn.commit()
    conn.close()

# ---------- AI RESPONSE GENERATION ----------
def generate_ai_response(user_input, context="general"):
    """Generate intelligent responses using OpenAI GPT"""
    if not client:
        return "AI service is not configured. Please set OPENAI_API_KEY environment variable."
    
    try:
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[
                {"role": "system", "content": f"You are a helpful IT support assistant. Context: {context}. Provide concise, helpful responses."},
                {"role": "user", "content": user_input}
            ],
            temperature=0.7,
            max_tokens=500
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"Error generating AI response: {e}")
        return "I couldn't generate a response at this time."

# ---------- AI-POWERED CLASSIFICATION ----------
def classify_issue_with_ai(text):
    """Use GenAI to classify issues intelligently"""
    if not client:
        return classify_issue(text)
    
    try:
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[
                {"role": "system", "content": "You are an IT support classifier. Analyze the issue and respond in JSON format with: {\"category\": \"Network|Hardware|Software|Database|Security|Other\", \"priority\": \"Critical|High|Medium|Low\", \"summary\": \"brief summary\"}"},
                {"role": "user", "content": f"Classify this IT issue: {text}"}
            ],
            temperature=0.5,
            max_tokens=200
        )
        result = json.loads(response.choices[0].message.content)
        return result.get('category', 'Other'), result.get('priority', 'Medium')
    except:
        # Fallback to keyword-based classification
        return classify_issue(text)

    # default
    return 'General', 'Low'

def classify_issue(text, language_hint=None):
    """Fallback keyword-based classification"""
    t = (text or '').lower()
    
    network_kw = ['internet', 'network', 'wifi', 'router', 'modem', 'vpn']
    hardware_kw = ['computer', 'system', 'pc', 'laptop', 'cpu', 'ram', 'printer']
    software_kw = ['software', 'app', 'application', 'install', 'update', 'crash', 'bug']
    
    if any(k in t for k in network_kw):
        return 'Network', 'High'
    if any(k in t for k in hardware_kw):
        return 'Hardware', 'High'
    if any(k in t for k in software_kw):
        return 'Software', 'Medium'
    
    return 'General', 'Low'


def get_department_and_assignee(category, issue_text):
    """Map category / keywords to a department and a responsible person."""
    issue_text = issue_text.lower()
    # Basic mapping by category
    mapping = {
        'Network': ('Networking', 'Nidhi (Network Lead)', 'nidhi.network@example.com'),
        'Hardware': ('Hardware', 'Rahul (Hardware Lead)', 'rahul.hardware@example.com'),
        'Software': ('Software', 'Sneha (Software Lead)', 'sneha.software@example.com'),
        'General': ('Support', 'Support Team', 'support@example.com')
    }

    # If specific keywords indicate a more precise owner, override
    if 'printer' in issue_text:
        return 'Hardware', 'Printer Admin', 'printer-admin@example.com'
    if 'vpn' in issue_text:
        return 'Networking', 'VPN Admin', 'vpn-admin@example.com'
    if 'email' in issue_text or 'sync' in issue_text:
        return 'Software', 'Mail Admin', 'mail-admin@example.com'

    return mapping.get(category, ('Support', 'Support Team', 'support@example.com'))


def send_resolution_notification(ticket):
    """Send resolution notification to the customer (email and/or SMS) in their language."""
    # ticket tuple fields: id, issue, category, priority, status, department, assignee, assignee_email, customer_email, customer_phone, language
    ticket_id = ticket[0]
    issue = ticket[1]
    category = ticket[2]
    priority = ticket[3]
    status = ticket[4]
    customer_email = ticket[8] if len(ticket) > 8 else None
    customer_phone = ticket[9] if len(ticket) > 9 else None
    language = (ticket[10] if len(ticket) > 10 and ticket[10] else 'English')

    # localized messages
    messages = {
        'English': {
            'subject': f'Your Helpdesk Ticket #{ticket_id} is Resolved',
            'body': f'Hello,\n\nYour ticket #{ticket_id} has been marked as resolved.\n\nIssue: {issue}\nCategory: {category}\nStatus: {status}\n\nIf you face further issues, please reopen the ticket or create a new one.\n\nRegards,\nIT Support'
        },
        'Hindi': {
            'subject': f'आपका हेल्पडेस्क टिकट #{ticket_id} हल हो गया है',
            'body': f'नमस्ते,\n\nआपका टिकट #{ticket_id} हल कर दिया गया है।\n\nसमस्या: {issue}\nश्रेणी: {category}\nस्थिति: {status}\n\nयदि समस्या बनी रहती है, तो कृपया टिकट फिर से खोलें या नया टिकट बनाएं।\n\nसादर,\nआईटी समर्थन'
        },
        'Telugu': {
            'subject': f'మీ హెల్ప్‌డెస్క్ టికెట్ #{ticket_id} పరిష్కరించబడింది',
            'body': f'హలో,\n\nమీ టికెట్ #{ticket_id} పరిష్కరించబడినట్లుగా గుర్తించారు.\n\nసమస్య: {issue}\nవర్గం: {category}\nస్థితి: {status}\n\nమరింత సహాయం అవసరమైతే, దయచేసి టికెట్ ను మళ్లీ తెరచండి లేదా కొత్త టికెట్ సృష్టించండి.\n\nధన్యవాదాలు,\nఐటి సపోర్ట్'
        }
    }

    msg = messages.get(language, messages['English'])

    if customer_email:
        send_email(customer_email, msg['subject'], msg['body'])
    if customer_phone:
        send_sms(customer_phone, msg['body'])


def send_feedback_thanks(ticket, rating, feedback_text):
    """Send a simple thank-you notification to the customer after they submit feedback."""
    ticket_id = ticket[0]
    customer_email = ticket[8] if len(ticket) > 8 else None
    customer_phone = ticket[9] if len(ticket) > 9 else None
    language = (ticket[10] if len(ticket) > 10 and ticket[10] else 'English')

    messages = {
        'English': {
            'subject': f'Thanks for your feedback on Ticket #{ticket_id}',
            'body': f'Thank you for your feedback on ticket #{ticket_id}.\n\nRating: {rating}\nFeedback: {feedback_text}\n\nRegards,\nIT Support'
        },
        'Hindi': {
            'subject': f'टिकट #{ticket_id} पर आपकी प्रतिक्रिया के लिए धन्यवाद',
            'body': f'टिकट #{ticket_id} पर आपकी प्रतिक्रिया के लिए धन्यवाद।\n\nरेटिंग: {rating}\nप्रतिक्रिया: {feedback_text}\n\nसादर,\nआईटी समर्थन'
        },
        'Telugu': {
            'subject': f'Ticket #{ticket_id} పై మీ అభిప్రాయానికి ధన్యవాదాలు',
            'body': f'Ticket #{ticket_id} పై మీ అభిప్రాయానికి ధన్యవాదాలు.\n\nరేటింగ్: {rating}\nఫీడ్‌బ్యాక్: {feedback_text}\n\nధన్యవాదాలు,\nఐటి సపోర్ట్'
        }
    }

    msg = messages.get(language, messages['English'])

    if customer_email:
        send_email(customer_email, msg['subject'], msg['body'])
    if customer_phone:
        send_sms(customer_phone, msg['body'])


def send_email(to_email, subject, body):
    """Send email using SMTP server configured via environment variables.

    Required env vars: SMTP_SERVER, SMTP_PORT, SMTP_USER, SMTP_PASS, FROM_EMAIL
    If not configured, function will skip sending and log to console.
    """
    smtp_server = os.environ.get('SMTP_SERVER')
    smtp_port = int(os.environ.get('SMTP_PORT', '0'))
    smtp_user = os.environ.get('SMTP_USER')
    smtp_pass = os.environ.get('SMTP_PASS')
    from_email = os.environ.get('FROM_EMAIL', smtp_user)

    if not smtp_server or not smtp_port or not smtp_user or not smtp_pass:
        print('SMTP not configured. Skipping email send to', to_email)
        return False

    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = from_email
    msg['To'] = to_email
    msg.set_content(body)

    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_server, smtp_port) as server:
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp_server, smtp_port) as server:
                server.starttls()
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
        print('Email sent to', to_email)
        return True
    except Exception as e:
        print('Failed to send email to', to_email, 'error:', e)
        return False


def send_sms(to_number, body):
    """Send SMS using Twilio if credentials are provided via env vars.

    Required env vars: TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM
    If not configured, will skip and log.
    """
    sid = os.environ.get('TWILIO_SID')
    token = os.environ.get('TWILIO_TOKEN')
    from_num = os.environ.get('TWILIO_FROM')

    if not sid or not token or not from_num:
        print('Twilio not configured. Skipping SMS to', to_number)
        return False

    url = f'https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json'
    data = {
        'From': from_num,
        'To': to_number,
        'Body': body
    }
    try:
        resp = requests.post(url, data=data, auth=(sid, token), timeout=10)
        if resp.status_code in (200, 201):
            print('SMS sent to', to_number)
            return True
        else:
            print('Failed to send SMS', resp.status_code, resp.text)
            return False
    except Exception as e:
        print('Exception sending SMS to', to_number, e)
        return False

def get_solutions(category, issue_text):
    """Fallback keyword-based solutions when AI is not available"""
    solutions = {
        "Network": ["• Check internet connection", "• Restart your router or modem", "• Try connecting to a different network", "• Disable VPN if enabled", "• Clear browser cache", "• Check DNS settings"],
        "Hardware": ["• Restart your computer", "• Check all cable connections", "• Update device drivers", "• Run system diagnostics", "• Check system temperature", "• Verify hardware compatibility"],
        "Software": ["• Update the application", "• Restart the application", "• Clear application cache", "• Reinstall the application", "• Check compatibility", "• Disable conflicting extensions"],
        "Database": ["• Check database connection", "• Verify credentials", "• Check disk space", "• Review database logs", "• Restart database service", "• Check permissions"],
        "Security": ["• Change your password", "• Enable two-factor authentication", "• Clear cookies and cache", "• Scan for malware", "• Review security settings", "• Update security software"],
        "Other": ["• Provide more details about the issue", "• Restart your device", "• Check for updates", "• Review documentation", "• Check error messages", "• Contact support"]
    }
    return "\n".join(solutions.get(category, solutions["Other"]))

# ---------- AUTO-SOLUTION GENERATOR ----------
def get_ai_solutions(issue_text, category):
    """Use GenAI to generate smart solutions for the issue"""
    if not client:
        return get_solutions(category, issue_text)
    
    try:
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[
                {"role": "system", "content": "You are an expert IT support technician. Generate 5-7 practical troubleshooting steps. Format each as a bullet point."},
                {"role": "user", "content": f"Generate troubleshooting solutions for this {category} issue: {issue_text}"}
            ],
            temperature=0.7,
            max_tokens=500
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"Error generating AI solutions: {e}")
        return get_solutions(category, issue_text)


# ---------- ADMIN INTERFACE ----------
def admin_required(fn):
    from functools import wraps
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('admin'):
            return redirect('/admin/login')
        return fn(*args, **kwargs)
    return wrapper


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    error = None
    if request.method == 'POST':
        pwd = request.form.get('password', '')
        if pwd and pwd == os.environ.get('ADMIN_PASSWORD', 'Nani@1110'):
            session['admin'] = True
            return redirect('/admin')
        error = 'Invalid password'
    return render_template('admin_login.html', error=error)


@app.route('/admin/logout')
def admin_logout():
    session.pop('admin', None)
    return redirect('/')


@app.route('/admin')
@admin_required
def admin_dashboard():
    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT * FROM tickets')
    tickets = cur.fetchall()
    conn.close()
    return render_template('admin.html', tickets=tickets)


@app.route('/admin/ticket/<int:ticket_id>/update', methods=['POST'])
@admin_required
def admin_update_ticket(ticket_id):
    # Allow updating a few fields from admin panel
    fields = {}
    for key in ('status', 'assignee', 'assignee_email', 'department', 'priority'):
        v = request.form.get(key)
        if v is not None:
            fields[key] = v

    if fields:
        set_clause = ', '.join(f"{k} = ?" for k in fields.keys())
        params = list(fields.values()) + [ticket_id]
        conn = get_db()
        cur = conn.cursor()
        cur.execute(f'UPDATE tickets SET {set_clause} WHERE id = ?', params)
        conn.commit()
        conn.close()

    return redirect('/admin')


@app.route('/admin/ticket/<int:ticket_id>/delete')
@admin_required
def admin_delete_ticket(ticket_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('DELETE FROM tickets WHERE id = ?', (ticket_id,))
    # Re-number IDs to keep sequential (same logic as delete_ticket)
    cur.execute('SELECT id FROM tickets ORDER BY id')
    remaining = cur.fetchall()
    for new_id, (old_id,) in enumerate(remaining, 1):
        if old_id != new_id:
            cur.execute('UPDATE tickets SET id = ? WHERE id = ?', (new_id, old_id))
    conn.commit()
    conn.close()
    return redirect('/admin')


@app.route('/admin/export')
@admin_required
def admin_export_csv():
    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT * FROM tickets')
    rows = cur.fetchall()
    cur.execute('PRAGMA table_info(tickets)')
    cols = [r[1] for r in cur.fetchall()]
    conn.close()

    import io, csv
    si = io.StringIO()
    writer = csv.writer(si)
    writer.writerow(cols)
    for r in rows:
        writer.writerow(r)
    output = make_response(si.getvalue())
    output.headers['Content-Disposition'] = 'attachment; filename=tickets.csv'
    output.headers['Content-type'] = 'text/csv'
    return output


@app.route('/admin/ticket/<int:ticket_id>/notify', methods=['POST'])
@admin_required
def admin_notify_customer(ticket_id):
    """Send resolution notification to customer via email/SMS."""
    notify_type = request.form.get('notify_type')  # 'email', 'sms', or 'both'
    
    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,))
    ticket = cur.fetchone()
    conn.close()
    
    if not ticket:
        return redirect('/admin')
    
    # ticket[4] = status, ticket[8] = customer_email, ticket[9] = customer_phone
    if ticket[4] != 'Resolved':
        return jsonify({'error': 'Ticket must be Resolved to notify'}), 400
    
    customer_email = ticket[8]
    customer_phone = ticket[9]
    ticket_id_val = ticket[0]
    issue = ticket[1]
    
    success_msg = []
    
    # Send email notification
    if notify_type in ('email', 'both') and customer_email:
        subject = f'✓ Your Support Ticket #{ticket_id_val} Has Been Resolved'
        body = f"""Dear Customer,

We are pleased to inform you that your support ticket #{ticket_id_val} has been successfully resolved.

Issue: {issue}

Our support team has completed the work on your request. If you have any further questions or concerns, please don't hesitate to contact us.

Thank you for using our support service!

Best regards,
GenAI Support Team"""
        if send_email(customer_email, subject, body):
            success_msg.append(f'✓ Email sent to {customer_email}')
        else:
            success_msg.append(f'✗ Failed to send email to {customer_email}')
    
    # Send SMS notification
    if notify_type in ('sms', 'both') and customer_phone:
        msg = f"Your support ticket #{ticket_id_val} has been resolved. Issue: {issue[:50]}... Our team has completed the work. Thank you!"
        if send_sms(customer_phone, msg):
            success_msg.append(f'✓ SMS sent to {customer_phone}')
        else:
            success_msg.append(f'✗ Failed to send SMS to {customer_phone}')
    
    # Store success/failure in session to display to admin
    notification_log = '\n'.join(success_msg)
    
    return redirect(f'/admin')

@app.route("/")
def login():
    return render_template("login.html")

@app.route("/dashboard")
def dashboard():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM tickets")
    tickets = cur.fetchall()
    conn.close()
    return render_template("dashboard.html", tickets=tickets)

@app.route("/raise", methods=["GET", "POST"])
def raise_ticket():
    if request.method == "POST":
        issue = request.form["issue"]
        customer_email = request.form.get('email')
        customer_phone = request.form.get('phone')
        language = request.form.get('language', 'English') or 'English'

        # Use AI-powered classification
        category, priority = classify_issue_with_ai(issue)
        
        # Generate AI response for the customer
        ai_response = generate_ai_response(issue, f"category: {category}, priority: {priority}")

        department, assignee, assignee_email = get_department_and_assignee(category, issue)

        conn = get_db()
        cur = conn.cursor()
        
        cur.execute("SELECT MAX(id) FROM tickets")
        max_id = cur.fetchone()[0]
        next_id = (max_id + 1) if max_id else 1
        
        cur.execute(
            "INSERT INTO tickets (id, issue, category, priority, status, department, assignee, assignee_email, customer_email, customer_phone, language) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (next_id, issue, category, priority, "In Progress", department, assignee, assignee_email, customer_email, customer_phone, language)
        )
        conn.commit()
        conn.close()

        # Send email with AI-generated response
        subject = f"Your Support Ticket #{next_id}: {category}"
        body = f"Thank you for contacting support!\n\nTicket ID: {next_id}\nCategory: {category}\nPriority: {priority}\n\nAI Response:\n{ai_response}\n\nA team member will follow up soon.\n\nRegards,\nGenAI Support Team"
        send_email(customer_email, subject, body)
        
        return redirect("/dashboard")

    return render_template("raiseticket.html")

@app.route('/voice', methods=['GET', 'POST'])
def voice_ticket():
    """Voice recording endpoint.
    GET: render a page with record/play/submit controls.
    POST: accept uploaded audio file (field 'audio'), try to transcribe if possible,
    then create a ticket the same way the text-based flow does.
    """
    if request.method == 'POST':
        audio_file = request.files.get('audio')
        language = 'English'
        issue = 'No description provided'

        if audio_file:
            # save uploads
            uploads_dir = os.path.join(os.getcwd(), 'uploads')
            os.makedirs(uploads_dir, exist_ok=True)
            fname = f"voice_{int(time.time())}.webm"
            save_path = os.path.join(uploads_dir, fname)
            try:
                audio_file.save(save_path)
            except Exception as e:
                print('Failed to save uploaded audio:', e)

            # If client provided a transcript in the form, prefer it
            client_transcript = request.form.get('transcript')
            if client_transcript:
                issue = client_transcript
            else:
                # Prefer server-side OpenAI Whisper transcription if API key is available
                transcribed = None
                try:
                    openai_api_key = os.environ.get('OPENAI_API_KEY')
                    if openai_api_key:
                        try:
                            import openai
                            openai.api_key = openai_api_key
                            # openai.Audio.transcribe is available in the openai package
                            with open(save_path, 'rb') as af:
                                resp = openai.Audio.transcribe("whisper-1", af)
                            # resp may be a dict-like or object with .text
                            if isinstance(resp, dict) and resp.get('text'):
                                issue = resp['text']
                            else:
                                issue = getattr(resp, 'text', issue)
                        except Exception as oe:
                            print('OpenAI transcription failed:', oe)
                            # fall back to local speech_recognition below
                            raise

                    # If no OpenAI key or OpenAI transcription failed, try local transcription
                    import speech_recognition as sr
                    from pydub import AudioSegment

                    # convert to wav for reliable transcription
                    wav_path = save_path + '.wav'
                    AudioSegment.from_file(save_path).export(wav_path, format='wav')

                    r = sr.Recognizer()
                    with sr.AudioFile(wav_path) as source:
                        audio_data = r.record(source)
                        transcribed = r.recognize_google(audio_data)
                        issue = transcribed
                except Exception as e:
                    # transcription not available or failed — keep a sensible placeholder
                    print('Transcription not available or failed:', e)
                    issue = f'Voice note received (saved as {fname})'

        # Classification, AI response and ticket creation (same as voice -> text flow)
        category, priority = classify_issue_with_ai(issue)
        ai_response = generate_ai_response(issue, f"category: {category}")

        department, assignee, assignee_email = get_department_and_assignee(category, issue)

        customer_email = None
        customer_phone = None

        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT MAX(id) FROM tickets")
        max_id = cur.fetchone()[0]
        next_id = (max_id + 1) if max_id else 1

        cur.execute(
            "INSERT INTO tickets (id, issue, category, priority, status, department, assignee, assignee_email, customer_email, customer_phone, language) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (next_id, issue, category, priority, "In Progress", department, assignee, assignee_email, customer_email, customer_phone, language)
        )
        conn.commit()
        conn.close()

        # Optionally send email with AI response (same as other flows)
        subject = f"Your Support Ticket #{next_id}: {category}"
        body = f"Thank you for contacting support!\n\nTicket ID: {next_id}\nCategory: {category}\nPriority: {priority}\n\nAI Response:\n{ai_response}\n\nA team member will follow up soon.\n\nRegards,\nGenAI Support Team"
        send_email(customer_email, subject, body)

        return redirect('/dashboard')

    # GET -> render a page that lets the user record and submit audio
    return render_template('voice.html')

@app.route("/solution/<int:ticket_id>")
def view_solution(ticket_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
    ticket = cur.fetchone()
    conn.close()
    
    if not ticket:
        return redirect("/dashboard")
    
    category = ticket[2]
    issue = ticket[1]
    
    # Use AI to generate smart solutions
    solutions = get_ai_solutions(issue, category)
    
    return render_template("solution.html", ticket=ticket, solutions=solutions)


@app.route('/ticket/<int:ticket_id>/update_status', methods=['POST'])
def update_ticket_status(ticket_id):
    """Update ticket status from solution page or other UI."""
    new_status = request.form.get('status')
    if not new_status:
        return redirect(f"/solution/{ticket_id}")

    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,))
    ticket = cur.fetchone()
    if not ticket:
        conn.close()
        return redirect('/dashboard')

    cur.execute('UPDATE tickets SET status = ? WHERE id = ?', (new_status, ticket_id))
    conn.commit()
    conn.close()

    # If marked resolved, optionally send notification
    if new_status.lower() == 'resolved':
        try:
            conn = get_db()
            cur = conn.cursor()
            cur.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,))
            updated = cur.fetchone()
            conn.close()
            send_resolution_notification(updated)
        except Exception as e:
            print('Error sending resolution notification after status change:', e)

    return redirect(f"/solution/{ticket_id}")


@app.route('/resolve/<int:ticket_id>')
def resolve_ticket(ticket_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,))
    ticket = cur.fetchone()
    if not ticket:
        conn.close()
        return redirect('/dashboard')

    # Generate resolution summary using AI
    issue = ticket[1]
    resolution_summary = generate_ai_response(f"Create a brief resolution summary for this ticket: {issue}", "resolution")
    
    cur.execute('UPDATE tickets SET status = ? WHERE id = ?', ('Resolved', ticket_id))
    conn.commit()

    # refresh ticket row and send notification
    cur.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,))
    updated = cur.fetchone()
    conn.close()

    try:
        send_resolution_notification(updated)
    except Exception as e:
        print('Error sending resolution notification:', e)

    return redirect('/dashboard')


@app.route('/feedback/<int:ticket_id>', methods=['GET', 'POST'])
def feedback(ticket_id):
    conn = get_db()
    cur = conn.cursor()
    cur.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,))
    ticket = cur.fetchone()
    if not ticket:
        conn.close()
        return redirect('/dashboard')

    if request.method == 'POST':
        rating = request.form.get('rating')
        feedback_text = request.form.get('feedback')

        # Generate AI response to feedback
        ai_feedback_response = generate_ai_response(f"User feedback ({rating}/5): {feedback_text}. Generate a professional thank you response.", "feedback")

        cur.execute('UPDATE tickets SET feedback_text = ?, feedback_rating = ? WHERE id = ?', (feedback_text, rating, ticket_id))
        conn.commit()

        # refresh ticket
        cur.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,))
        updated = cur.fetchone()
        conn.close()

        try:
            send_feedback_thanks(updated, rating, feedback_text)
        except Exception as e:
            print('Error sending feedback thanks:', e)

        return redirect('/dashboard')

    conn.close()
    return render_template('feedback.html', ticket=ticket)

@app.route("/delete/<int:ticket_id>")
def delete_ticket(ticket_id):
    conn = get_db()
    cur = conn.cursor()
    
    # Delete the ticket
    cur.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
    
    # Renumber all remaining tickets sequentially starting from 1
    cur.execute("SELECT id FROM tickets ORDER BY id")
    remaining_tickets = cur.fetchall()
    
    # Update all IDs to be sequential (1, 2, 3, ...)
    for new_id, (old_id,) in enumerate(remaining_tickets, 1):
        if old_id != new_id:
            cur.execute("UPDATE tickets SET id = ? WHERE id = ?", (new_id, old_id))
    
    conn.commit()
    conn.close()
    
    return redirect("/dashboard")

# ---------- AI CHAT ENDPOINT ----------
@app.route('/api/chat', methods=['POST'])
def chat():
    """Real-time chat with GenAI for support queries"""
    data = request.json
    user_message = data.get('message', '')
    ticket_id = data.get('ticket_id')
    
    # Get ticket context if provided
    context = ""
    if ticket_id:
        conn = get_db()
        cur = conn.cursor()
        cur.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,))
        ticket = cur.fetchone()
        conn.close()
        if ticket:
            context = f"Ticket #{ticket_id}: {ticket[1]}"
    
    # Generate AI response
    response = generate_ai_response(user_message, context)
    
    return jsonify({'response': response})

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
