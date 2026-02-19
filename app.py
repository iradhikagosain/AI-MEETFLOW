<<<<<<< HEAD
from flask import Flask, render_template, request, redirect, url_for, Response,send_file
import cv2
import os
from flask_socketio import SocketIO, emit, join_room, leave_room
import random
import string
from deepface import DeepFace
import base64
import numpy as np
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from io import BytesIO


app = Flask(__name__)
socketio = SocketIO(app)
users={}
rooms = {}
ai_history = {}
scan_result = "FAILED"
FACE_FOLDER = "faces"

BASE_URL = "https://juan-exopathic-dayfly.ngrok-free.dev"

if not os.path.exists(FACE_FOLDER):
    os.makedirs(FACE_FOLDER)


face_detector = cv2.CascadeClassifier(
    cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
)


@app.after_request
def add_ngrok_header(response):
    response.headers["ngrok-skip-browser-warning"] = "true"
    return response

# -------------------------
# AUTH PAGE
# -------------------------
@app.route("/")
def home():
    return render_template("auth.html")

# -------------------------
# SIGNUP (SAVE FACE IMAGE)
# -------------------------
@app.route("/signup", methods=["POST"])
def signup():
    name = request.form["name"]
    email = request.form["email"]
    password = request.form["password"]
    image = request.files["image"]

    # Save face image
    img_path = os.path.join(FACE_FOLDER, f"{email}.jpg")
    image.save(img_path)

    # Store user info in backend
    users[email] = {
        "name": name,
        "password": password,
        "image": img_path
    }

    print("Users Stored:", users)   # debug view in terminal

    return redirect(url_for("home"))

# -------------------------
# SCANNER PAGE
# -------------------------
@app.route("/scanner")
def scanner():
    return render_template("scanner.html")


def generate_room_code():
    parts = []
    for _ in range(3):
        parts.append(''.join(random.choices(string.ascii_lowercase, k=4)))
    return "-".join(parts)

# -------------------------
# CAMERA STREAM + MATCHING
# -------------------------
def compare_faces(frame):

    print("\n----- RUNNING FACE COMPARISON -----")

    gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray_frame = cv2.equalizeHist(gray_frame)

    faces_live = face_detector.detectMultiScale(gray_frame, 1.3, 5)

    if len(faces_live) == 0:
        print("❌ No LIVE face detected")
        return False

    (x, y, w, h) = faces_live[0]
    live_face = gray_frame[y:y+h, x:x+w]
    live_face = cv2.resize(live_face, (200,200))

    for filename in os.listdir(FACE_FOLDER):

        img_path = os.path.join(FACE_FOLDER, filename)
        print("Checking stored image:", img_path)

        stored_img = cv2.imread(img_path)

        if stored_img is None:
            print("❌ Could not load image")
            continue

        stored_gray = cv2.cvtColor(stored_img, cv2.COLOR_BGR2GRAY)
        stored_gray = cv2.equalizeHist(stored_gray)

        stored_faces = face_detector.detectMultiScale(stored_gray,1.3,5)

        if len(stored_faces) == 0:
            print("❌ No face in stored image")
            continue

        (sx, sy, sw, sh) = stored_faces[0]

        stored_face = stored_gray[sy:sy+sh, sx:sx+sw]
        stored_face = cv2.resize(stored_face,(200,200))

        diff = cv2.absdiff(live_face, stored_face)
        score = diff.mean()

        print("Face Difference Score:", score)

        if score < 75:
            print("🎯 MATCH FOUND")
            return True

    print("❌ NO MATCHES FOUND")
    return False


import time

def generate_frames():
    global scan_result
    scan_result = "FAILED"

    camera = cv2.VideoCapture(0)

    start_time = time.time()
    recognition_success = False

    while True:

        success, frame = camera.read()

        if not success:
            print("Camera frame not received — retrying...")
            continue

        elapsed = time.time() - start_time
        print("Start time : ",start_time)
        print("Elapsed time : ",elapsed)
        # run recognition during 10 seconds
        if elapsed <= 10:
            if compare_faces(frame):
                scan_result = "SUCCESS"

        # ALWAYS STREAM VIDEO (never send text/plain)
        ret, buffer = cv2.imencode('.jpg', frame)
        frame = buffer.tobytes()

        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')

        # stop camera after 10 sec
        if elapsed > 10:
            break

    camera.release()
    cv2.destroyAllWindows()
    time.sleep(1)

@app.route("/camera-feed")
def camera_feed():
    return Response(generate_frames(),
        mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route("/check-result")
def check_result():
    global scan_result
    return scan_result

@app.route("/start-meeting")
def start_meeting():
    room = generate_room_code()
    return redirect(url_for("meeting", room=room))

# -------------------------
# DASHBOARD
# -------------------------
@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html")

@app.route("/meeting/<room_id>")
def meeting(room_id):

    username = "User-" + str(uuid.uuid4())[:4]   # ⭐ UNIQUE NAME

    return render_template(
        "meeting.html",
        room_id=room_id,
        username=username
    )

@app.route("/meet")
def meet_home():
    return render_template("meet_home.html")

import uuid
from flask import jsonify

@app.route("/create-meeting")
def create_meeting():

    room_id = str(uuid.uuid4())[:8]   # short clean id
    ip = get_local_ip()

    meeting_link = f"{BASE_URL}/meeting/{room_id}"

    return jsonify({
        "room": room_id,
        "link": meeting_link
    })

@socketio.on("join")
def on_join(data):
    room = data["room"]
    join_room(room)
    emit("user-joined", broadcast=True, to=room)


@socketio.on("join-room")
def handle_join(data):

    room = data.get("room")
    username = data.get("name", "User")

    join_room(room)

    if room not in rooms:
        rooms[room] = {}

    # ✅ store SID → username mapping
    rooms[room][request.sid] = username

    print("ROOM STATE:", rooms)

    emit("user-connected", request.sid, room=room, include_self=False)

    # ⭐ send USERNAMES not SID
    socketio.emit("update-users", list(rooms[room].values()), room=room)



@socketio.on("offer")
def offer(data):
    emit("offer", {
        "offer": data["offer"],
        "from": request.sid
    }, room=data["target"])

@socketio.on("answer")
def answer(data):
    emit("answer", {
        "answer": data["answer"],
        "from": request.sid
    }, room=data["target"])

@socketio.on("ice-candidate")
def ice(data):
    emit("ice-candidate", {
        "candidate": data["candidate"],
        "from": request.sid
    }, room=data["target"])

@socketio.on("signal")
def signal(data):

    room = data["room"]

    emit("signal", {
        "id": request.sid,
        "signal": data["signal"]
    }, room=room, include_self=False)

@socketio.on("leave-room")
def handle_leave(data):

    room = data["room"]
    sid = request.sid

    if room in rooms and sid in rooms[room]:
        del rooms[room][sid]   # ✅ NOT remove()

    leave_room(room)

    emit("user-disconnected", sid, room=room)
    socketio.emit("update-users", list(rooms[room].values()), room=room)

@socketio.on("disconnect")
def on_disconnect():

    sid = request.sid

    for room in list(rooms.keys()):
        if sid in rooms[room]:

            del rooms[room][sid]   # ✅ remove from dict

            emit("user-disconnected", sid, room=room)
            socketio.emit("update-users", list(rooms[room].values()), room=room)

@socketio.on("ai-frame")
def ai_frame(data):

    room = data["room"]
    image_data = data["image"]
    user_id = request.sid

    try:

        # decode base64 image
        header, encoded = image_data.split(",",1)
        img = base64.b64decode(encoded)

        nparr = np.frombuffer(img, np.uint8)
        frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

        # ---- EMOTION ANALYSIS ----
        result = DeepFace.analyze(
            frame,
            actions=["emotion"],
            enforce_detection=False
        )

        emotion = result[0]["dominant_emotion"]

        # ---- SIMPLE FOCUS MODEL ----
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = face_detector.detectMultiScale(gray,1.3,5)

        face_present = len(faces) > 0

        focus = 90 if face_present else 20
        distraction = 100 - focus

        away = not face_present 

        socketio.emit(
            "ai-update",
            {
                "user": user_id,
                "emotion": emotion,
                "focus": focus,
                "distraction": distraction,
                "away": away
            },
            room=room
        )

        if user_id not in ai_history:
            ai_history[user_id] = {
                "focus": [],
                "distraction": [],
                "emotion": []
            }

        ai_history[user_id]["focus"].append(focus)
        ai_history[user_id]["distraction"].append(distraction)
        ai_history[user_id]["emotion"].append(emotion)


    except Exception as e:
        print("AI ERROR:",e)

@app.route("/get-report/<room>")
def get_report(room):

    report = []

    if room in rooms:
        for sid, username in rooms[room].items():

            history = ai_history.get(sid, {})

            report.append({
                "name": username,   # ⭐ REAL NAME
                "focus": history.get("focus", []),
                "distraction": history.get("distraction", []),
                "emotion": history.get("emotion", [])
            })

    return jsonify(report)


@app.route("/generate-report", methods=["POST"])
def generate_report():

    data = request.json

    buffer = BytesIO()

    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4
    )

    styles = getSampleStyleSheet()
    story = []

    title_style = ParagraphStyle(
        "title",
        fontSize=18,
        textColor=colors.darkblue
    )

    story.append(Paragraph("AI MeetFlow Daily Focus Report", title_style))
    story.append(Spacer(1,20))

    for user, stats in data.items():

        focus_avg = 0
        if len(stats["focusHistory"])>0:
            focus_avg = sum(stats["focusHistory"]) / len(stats["focusHistory"])

        emotions = stats["emotionHistory"]
        top_emotion = max(set(emotions), key=emotions.count) if emotions else "N/A"

        distractions = stats["distractions"]

        txt = f"""
        <b>User:</b> {user}<br/>
        Avg Focus: {round(focus_avg,2)}%<br/>
        Dominant Emotion: {top_emotion}<br/>
        Distractions Count: {distractions}<br/><br/>
        """

        story.append(Paragraph(txt, styles["Normal"]))
        story.append(Spacer(1,12))

    pdf.build(story)

    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="MeetFlow_Report.pdf",
        mimetype="application/pdf"
    )



import socket

def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # dummy connection to detect IP
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip

if __name__ == "__main__":
    local_ip = get_local_ip()

    print("\n🚀 AI MeetFlow Server Running")
    print("👉 Local URL:   http://127.0.0.1:5000")
    print(f"👉 Network URL: http://{local_ip}:5000\n")

=======
from flask import Flask, render_template, request, redirect, url_for, Response,send_file
import cv2
import os
from flask_socketio import SocketIO, emit, join_room, leave_room
import random
import string
from deepface import DeepFace
import base64
import numpy as np
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from io import BytesIO


app = Flask(__name__)
socketio = SocketIO(app)
users={}
rooms = {}
ai_history = {}
scan_result = "FAILED"
FACE_FOLDER = "faces"

BASE_URL = "https://juan-exopathic-dayfly.ngrok-free.dev"

if not os.path.exists(FACE_FOLDER):
    os.makedirs(FACE_FOLDER)


face_detector = cv2.CascadeClassifier(
    cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
)


@app.after_request
def add_ngrok_header(response):
    response.headers["ngrok-skip-browser-warning"] = "true"
    return response

# -------------------------
# AUTH PAGE
# -------------------------
@app.route("/")
def home():
    return render_template("auth.html")

# -------------------------
# SIGNUP (SAVE FACE IMAGE)
# -------------------------
@app.route("/signup", methods=["POST"])
def signup():
    name = request.form["name"]
    email = request.form["email"]
    password = request.form["password"]
    image = request.files["image"]

    # Save face image
    img_path = os.path.join(FACE_FOLDER, f"{email}.jpg")
    image.save(img_path)

    # Store user info in backend
    users[email] = {
        "name": name,
        "password": password,
        "image": img_path
    }

    print("Users Stored:", users)   # debug view in terminal

    return redirect(url_for("home"))

# -------------------------
# SCANNER PAGE
# -------------------------
@app.route("/scanner")
def scanner():
    return render_template("scanner.html")


def generate_room_code():
    parts = []
    for _ in range(3):
        parts.append(''.join(random.choices(string.ascii_lowercase, k=4)))
    return "-".join(parts)

# -------------------------
# CAMERA STREAM + MATCHING
# -------------------------
def compare_faces(frame):

    print("\n----- RUNNING FACE COMPARISON -----")

    gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray_frame = cv2.equalizeHist(gray_frame)

    faces_live = face_detector.detectMultiScale(gray_frame, 1.3, 5)

    if len(faces_live) == 0:
        print("❌ No LIVE face detected")
        return False

    (x, y, w, h) = faces_live[0]
    live_face = gray_frame[y:y+h, x:x+w]
    live_face = cv2.resize(live_face, (200,200))

    for filename in os.listdir(FACE_FOLDER):

        img_path = os.path.join(FACE_FOLDER, filename)
        print("Checking stored image:", img_path)

        stored_img = cv2.imread(img_path)

        if stored_img is None:
            print("❌ Could not load image")
            continue

        stored_gray = cv2.cvtColor(stored_img, cv2.COLOR_BGR2GRAY)
        stored_gray = cv2.equalizeHist(stored_gray)

        stored_faces = face_detector.detectMultiScale(stored_gray,1.3,5)

        if len(stored_faces) == 0:
            print("❌ No face in stored image")
            continue

        (sx, sy, sw, sh) = stored_faces[0]

        stored_face = stored_gray[sy:sy+sh, sx:sx+sw]
        stored_face = cv2.resize(stored_face,(200,200))

        diff = cv2.absdiff(live_face, stored_face)
        score = diff.mean()

        print("Face Difference Score:", score)

        if score < 75:
            print("🎯 MATCH FOUND")
            return True

    print("❌ NO MATCHES FOUND")
    return False


import time

def generate_frames():
    global scan_result
    scan_result = "FAILED"

    camera = cv2.VideoCapture(0)

    start_time = time.time()
    recognition_success = False

    while True:

        success, frame = camera.read()

        if not success:
            print("Camera frame not received — retrying...")
            continue

        elapsed = time.time() - start_time
        print("Start time : ",start_time)
        print("Elapsed time : ",elapsed)
        # run recognition during 10 seconds
        if elapsed <= 10:
            if compare_faces(frame):
                scan_result = "SUCCESS"

        # ALWAYS STREAM VIDEO (never send text/plain)
        ret, buffer = cv2.imencode('.jpg', frame)
        frame = buffer.tobytes()

        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')

        # stop camera after 10 sec
        if elapsed > 10:
            break

    camera.release()
    cv2.destroyAllWindows()
    time.sleep(1)

@app.route("/camera-feed")
def camera_feed():
    return Response(generate_frames(),
        mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route("/check-result")
def check_result():
    global scan_result
    return scan_result

@app.route("/start-meeting")
def start_meeting():
    room = generate_room_code()
    return redirect(url_for("meeting", room=room))

# -------------------------
# DASHBOARD
# -------------------------
@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html")

@app.route("/meeting/<room_id>")
def meeting(room_id):

    username = "User-" + str(uuid.uuid4())[:4]   # ⭐ UNIQUE NAME

    return render_template(
        "meeting.html",
        room_id=room_id,
        username=username
    )

@app.route("/meet")
def meet_home():
    return render_template("meet_home.html")

import uuid
from flask import jsonify

@app.route("/create-meeting")
def create_meeting():

    room_id = str(uuid.uuid4())[:8]   # short clean id
    ip = get_local_ip()

    meeting_link = f"{BASE_URL}/meeting/{room_id}"

    return jsonify({
        "room": room_id,
        "link": meeting_link
    })

@socketio.on("join")
def on_join(data):
    room = data["room"]
    join_room(room)
    emit("user-joined", broadcast=True, to=room)


@socketio.on("join-room")
def handle_join(data):

    room = data.get("room")
    username = data.get("name", "User")

    join_room(room)

    if room not in rooms:
        rooms[room] = {}

    # ✅ store SID → username mapping
    rooms[room][request.sid] = username

    print("ROOM STATE:", rooms)

    emit("user-connected", request.sid, room=room, include_self=False)

    # ⭐ send USERNAMES not SID
    socketio.emit("update-users", list(rooms[room].values()), room=room)



@socketio.on("offer")
def offer(data):
    emit("offer", {
        "offer": data["offer"],
        "from": request.sid
    }, room=data["target"])

@socketio.on("answer")
def answer(data):
    emit("answer", {
        "answer": data["answer"],
        "from": request.sid
    }, room=data["target"])

@socketio.on("ice-candidate")
def ice(data):
    emit("ice-candidate", {
        "candidate": data["candidate"],
        "from": request.sid
    }, room=data["target"])

@socketio.on("signal")
def signal(data):

    room = data["room"]

    emit("signal", {
        "id": request.sid,
        "signal": data["signal"]
    }, room=room, include_self=False)

@socketio.on("leave-room")
def handle_leave(data):

    room = data["room"]
    sid = request.sid

    if room in rooms and sid in rooms[room]:
        del rooms[room][sid]   # ✅ NOT remove()

    leave_room(room)

    emit("user-disconnected", sid, room=room)
    socketio.emit("update-users", list(rooms[room].values()), room=room)

@socketio.on("disconnect")
def on_disconnect():

    sid = request.sid

    for room in list(rooms.keys()):
        if sid in rooms[room]:

            del rooms[room][sid]   # ✅ remove from dict

            emit("user-disconnected", sid, room=room)
            socketio.emit("update-users", list(rooms[room].values()), room=room)

@socketio.on("ai-frame")
def ai_frame(data):

    room = data["room"]
    image_data = data["image"]
    user_id = request.sid

    try:

        # decode base64 image
        header, encoded = image_data.split(",",1)
        img = base64.b64decode(encoded)

        nparr = np.frombuffer(img, np.uint8)
        frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

        # ---- EMOTION ANALYSIS ----
        result = DeepFace.analyze(
            frame,
            actions=["emotion"],
            enforce_detection=False
        )

        emotion = result[0]["dominant_emotion"]

        # ---- SIMPLE FOCUS MODEL ----
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = face_detector.detectMultiScale(gray,1.3,5)

        face_present = len(faces) > 0

        focus = 90 if face_present else 20
        distraction = 100 - focus

        away = not face_present 

        socketio.emit(
            "ai-update",
            {
                "user": user_id,
                "emotion": emotion,
                "focus": focus,
                "distraction": distraction,
                "away": away
            },
            room=room
        )

        if user_id not in ai_history:
            ai_history[user_id] = {
                "focus": [],
                "distraction": [],
                "emotion": []
            }

        ai_history[user_id]["focus"].append(focus)
        ai_history[user_id]["distraction"].append(distraction)
        ai_history[user_id]["emotion"].append(emotion)


    except Exception as e:
        print("AI ERROR:",e)

@app.route("/get-report/<room>")
def get_report(room):

    report = []

    if room in rooms:
        for sid, username in rooms[room].items():

            history = ai_history.get(sid, {})

            report.append({
                "name": username,   # ⭐ REAL NAME
                "focus": history.get("focus", []),
                "distraction": history.get("distraction", []),
                "emotion": history.get("emotion", [])
            })

    return jsonify(report)


@app.route("/generate-report", methods=["POST"])
def generate_report():

    data = request.json

    buffer = BytesIO()

    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4
    )

    styles = getSampleStyleSheet()
    story = []

    title_style = ParagraphStyle(
        "title",
        fontSize=18,
        textColor=colors.darkblue
    )

    story.append(Paragraph("AI MeetFlow Daily Focus Report", title_style))
    story.append(Spacer(1,20))

    for user, stats in data.items():

        focus_avg = 0
        if len(stats["focusHistory"])>0:
            focus_avg = sum(stats["focusHistory"]) / len(stats["focusHistory"])

        emotions = stats["emotionHistory"]
        top_emotion = max(set(emotions), key=emotions.count) if emotions else "N/A"

        distractions = stats["distractions"]

        txt = f"""
        <b>User:</b> {user}<br/>
        Avg Focus: {round(focus_avg,2)}%<br/>
        Dominant Emotion: {top_emotion}<br/>
        Distractions Count: {distractions}<br/><br/>
        """

        story.append(Paragraph(txt, styles["Normal"]))
        story.append(Spacer(1,12))

    pdf.build(story)

    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="MeetFlow_Report.pdf",
        mimetype="application/pdf"
    )



import socket

def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # dummy connection to detect IP
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip

if __name__ == "__main__":
    local_ip = get_local_ip()

    print("\n🚀 AI MeetFlow Server Running")
    print("👉 Local URL:   http://127.0.0.1:5000")
    print(f"👉 Network URL: http://{local_ip}:5000\n")

>>>>>>> 0ca289d176daef7450a19973bedd7524a6255299
    socketio.run(app, host="0.0.0.0", port=5000, debug=True)