import sys
import sqlite3
import hashlib
from typing import List, Dict, Any, Optional

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel,
    QPushButton, QStackedWidget, QLineEdit, QFormLayout,
    QTableWidget, QTableWidgetItem, QHeaderView, QHBoxLayout,
    QMessageBox, QComboBox, QDialog, QFrame
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QColor, QPixmap


# ================================================================
# Helper functions for (simple) password hashing
# ================================================================

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def verify_password(plain: str, stored: str) -> bool:
    if plain == stored:
        return True
    return hash_password(plain) == stored


# ================================================================
# 1) CORE LOGIC CLASSES (Database Manager)
# ================================================================

class DatabaseManager:
    def __init__(self, db_path="ece_registration.db"):
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.cur = self.conn.cursor()
        self._create_all_tables()
        self._upgrade_schema_if_needed()

    def _create_all_tables(self):
        # --- Users and Students ---
        self.cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                password TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'student'))
            )
        """)
        self.cur.execute("""
            CREATE TABLE IF NOT EXISTS students (
                student_id INTEGER PRIMARY KEY,
                user_id TEXT UNIQUE,
                name TEXT,
                email TEXT,
                program TEXT,
                level TEXT,
                FOREIGN KEY(user_id) REFERENCES users(user_id)
            )
        """)
        self.cur.execute("""
            CREATE TABLE IF NOT EXISTS transcripts (
                student_id INTEGER,
                course_code TEXT,
                grade TEXT
            )
        """)

        # --- Courses & related tables ---
        self.cur.execute("""
            CREATE TABLE IF NOT EXISTS courses (
                course_code TEXT PRIMARY KEY,
                name TEXT,
                credits INTEGER,
                max_capacity INTEGER,
                lecture_hours INTEGER DEFAULT 0,
                lab_hours INTEGER DEFAULT 0
            )
        """)
        self.cur.execute("""
            CREATE TABLE IF NOT EXISTS prerequisites (
                course_code TEXT,
                prereq_code TEXT
            )
        """)
        self.cur.execute("""
            CREATE TABLE IF NOT EXISTS program_plans (
                course_code TEXT,
                program TEXT,
                level TEXT
            )
        """)
        self.cur.execute("""
            CREATE TABLE IF NOT EXISTS schedules (
                course_code TEXT,
                day TEXT,
                start_time INTEGER,
                end_time INTEGER
            )
        """)
        self.cur.execute("""
            CREATE TABLE IF NOT EXISTS registrations (
                student_id INTEGER,
                course_code TEXT,
                UNIQUE(student_id, course_code)
            )
        """)
        self.cur.execute("""
            CREATE TABLE IF NOT EXISTS waitlists (
                student_id INTEGER,
                course_code TEXT
            )
        """)
        self.conn.commit()

    def _upgrade_schema_if_needed(self):
        self.cur.execute("PRAGMA table_info(students)")
        cols = [row["name"] for row in self.cur.fetchall()]
        if "email" not in cols:
            self.cur.execute("ALTER TABLE students ADD COLUMN email TEXT")

        self.cur.execute("PRAGMA table_info(courses)")
        cols = [row["name"] for row in self.cur.fetchall()]
        if "lecture_hours" not in cols:
            self.cur.execute("ALTER TABLE courses ADD COLUMN lecture_hours INTEGER DEFAULT 0")
        if "lab_hours" not in cols:
            self.cur.execute("ALTER TABLE courses ADD COLUMN lab_hours INTEGER DEFAULT 0")

        self.conn.commit()

    # ------------------------------------------------------------
    # Authentication & student profile
    # ------------------------------------------------------------
    def get_user_credentials(self, user_id: str):
        self.cur.execute("SELECT password, role FROM users WHERE user_id = ?", (user_id,))
        return self.cur.fetchone()

    def get_student_profile(self, user_id: str):
        self.cur.execute("""
            SELECT student_id, name, email, program, level
            FROM students WHERE user_id = ?
        """, (user_id,))
        return self.cur.fetchone()

    def get_student_transcript(self, student_id: int) -> List[sqlite3.Row]:
        self.cur.execute("""
            SELECT course_code, grade FROM transcripts
            WHERE student_id = ?
        """, (student_id,))
        return self.cur.fetchall()

    def get_student_registrations(self, student_id: int) -> List[str]:
        self.cur.execute("""
            SELECT course_code FROM registrations
            WHERE student_id = ?
        """, (student_id,))
        return [row["course_code"] for row in self.cur.fetchall()]

    def create_student_account(
        self,
        user_id: str,
        password: str,
        student_id: int,
        name: str,
        email: str,
        program: str,
        level: str = ""
    ):
        self.cur.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,))
        if self.cur.fetchone():
            raise ValueError("User ID already exists.")

        self.cur.execute("SELECT 1 FROM students WHERE student_id = ?", (student_id,))
        if self.cur.fetchone():
            raise ValueError("Student ID already exists.")

        self.cur.execute("SELECT 1 FROM students WHERE email = ?", (email,))
        if self.cur.fetchone():
            raise ValueError("Email already used.")

        hashed = hash_password(password)

        self.cur.execute(
            "INSERT INTO users (user_id, password, role) VALUES (?, ?, 'student')",
            (user_id, hashed)
        )
        self.cur.execute("""
            INSERT INTO students (student_id, user_id, name, email, program, level)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (student_id, user_id, name, email, program, level))
        self.conn.commit()

    # ------------------------------------------------------------
    # Course, schedule, program plan
    # ------------------------------------------------------------
    def get_course_full_details(self, course_code: str):
        self.cur.execute("""
            SELECT course_code, name, credits,
                   max_capacity, lecture_hours, lab_hours
            FROM courses WHERE course_code = ?
        """, (course_code,))
        course = self.cur.fetchone()
        if not course:
            return None

        self.cur.execute("""
            SELECT prereq_code FROM prerequisites
            WHERE course_code = ?
        """, (course_code,))
        prereqs = [row["prereq_code"] for row in self.cur.fetchall()]

        self.cur.execute("""
            SELECT day, start_time, end_time
            FROM schedules WHERE course_code = ?
        """, (course_code,))
        schedule = [dict(row) for row in self.cur.fetchall()]

        self.cur.execute("""
            SELECT COUNT(*) AS cnt
            FROM registrations
            WHERE course_code = ?
        """, (course_code,))
        enrollment = self.cur.fetchone()["cnt"]

        details = dict(course)
        details["enrollment"] = enrollment
        details["prerequisites"] = prereqs
        details["schedule"] = schedule
        return details

    def get_all_course_summaries(self):
        self.cur.execute("""
            SELECT course_code, name, credits,
                   max_capacity, lecture_hours, lab_hours
            FROM courses
        """)
        return [tuple(row) for row in self.cur.fetchall()]

    def insert_course_and_related(
        self,
        code: str,
        name: str,
        credits: int,
        capacity: int,
        lecture_hours: int,
        lab_hours: int,
        prereqs: List[str],
        day: Optional[str],
        start_time: Optional[int],
        end_time: Optional[int]
    ):
        self.cur.execute("SELECT 1 FROM courses WHERE course_code = ?", (code,))
        if self.cur.fetchone():
            raise ValueError(f"Course code '{code}' already exists.")

        for p in prereqs:
            self.cur.execute("SELECT 1 FROM courses WHERE course_code = ?", (p,))
            if not self.cur.fetchone():
                raise ValueError(f"Prerequisite '{p}' is not a valid course.")

        self.cur.execute("""
            INSERT INTO courses
            (course_code, name, credits, max_capacity, lecture_hours, lab_hours)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (code, name, credits, capacity, lecture_hours, lab_hours))

        for p in prereqs:
            self.cur.execute("""
                INSERT INTO prerequisites (course_code, prereq_code)
                VALUES (?, ?)
            """, (code, p))

        if day and start_time is not None and end_time is not None:
            self.cur.execute("""
                INSERT INTO schedules (course_code, day, start_time, end_time)
                VALUES (?, ?, ?, ?)
            """, (code, day, start_time, end_time))

        self.conn.commit()

    def register_course(self, student_id: int, course_code: str):
        self.cur.execute("""
            INSERT OR IGNORE INTO registrations (student_id, course_code)
            VALUES (?, ?)
        """, (student_id, course_code))
        self.conn.commit()

    def add_to_waitlist(self, student_id: int, course_code: str):
        self.cur.execute("""
            INSERT INTO waitlists (student_id, course_code)
            VALUES (?, ?)
        """, (student_id, course_code))
        self.conn.commit()

    def get_course_stats(self):
        self.cur.execute("""
            SELECT c.course_code, c.name,
                   COUNT(r.student_id) AS enrolled,
                   c.max_capacity AS capacity
            FROM courses c
            LEFT JOIN registrations r
            ON c.course_code = r.course_code
            GROUP BY c.course_code, c.name, c.max_capacity
        """)
        rows = []
        for row in self.cur.fetchall():
            enrolled = row["enrolled"]
            cap = row["capacity"] if row["capacity"] else 0
            fill = (enrolled / cap * 100.0) if cap > 0 else 0.0
            rows.append((row["course_code"], row["name"], enrolled, cap, round(fill, 1)))
        return rows

    # ------------------------------------------------------------
    # NEW: delete course & drop course
    # ------------------------------------------------------------
    def delete_course_everywhere(self, course_code: str):
        """Delete a course and all its related data (schedules, regs, waitlists, prereqs, plans)."""
        self.cur.execute("DELETE FROM registrations WHERE course_code = ?", (course_code,))
        self.cur.execute("DELETE FROM waitlists WHERE course_code = ?", (course_code,))
        self.cur.execute("DELETE FROM schedules WHERE course_code = ?", (course_code,))
        self.cur.execute("DELETE FROM prerequisites WHERE course_code = ?", (course_code,))
        self.cur.execute("DELETE FROM program_plans WHERE course_code = ?", (course_code,))
        self.cur.execute("DELETE FROM courses WHERE course_code = ?", (course_code,))
        self.conn.commit()

    def drop_student_course(self, student_id: int, course_code: str):
        """Remove a specific course from one student's registrations / waitlist."""
        self.cur.execute(
            "DELETE FROM registrations WHERE student_id = ? AND course_code = ?",
            (student_id, course_code),
        )
        self.cur.execute(
            "DELETE FROM waitlists WHERE student_id = ? AND course_code = ?",
            (student_id, course_code),
        )
        self.conn.commit()


# ================================================================
# 2) OBJECT MODELS
# ================================================================

class Course:
    def __init__(self, data: Dict[str, Any]):
        self.code = data["course_code"]
        self.name = data["name"]
        self.credits = data["credits"]
        self.max_capacity = data["max_capacity"]
        self.lecture_hours = data.get("lecture_hours", 0)
        self.lab_hours = data.get("lab_hours", 0)
        self.current_enrollment = data["enrollment"]
        self.prerequisites = data["prerequisites"]
        self.schedule = data["schedule"]

    def is_full(self) -> bool:
        return self.current_enrollment >= self.max_capacity

    def get_schedule_string(self):
        if not self.schedule:
            return "TBA"
        parts = []
        for s in self.schedule:
            parts.append(f"{s['day']} {s['start_time']}:00-{s['end_time']}:00")
        return " & ".join(parts)


class Student:
    def __init__(self, data: Dict[str, Any], transcript_rows: List[sqlite3.Row]):
        self.student_id = data["student_id"]
        self.user_id = data["user_id"]
        self.name = data["name"]
        self.email = data["email"]
        self.program = data["program"]
        self.level = data["level"]  # not used in logic anymore
        self.transcript_rows = transcript_rows
        self.transcript = [row["course_code"] for row in transcript_rows]
        self.max_credits = 18
        self.min_credits = 12


# ================================================================
# 3) REGISTRATION SYSTEM (Business Logic)
# ================================================================

class RegistrationSystem:
    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager
        self.current_user: Optional[Student] = None

    def _load_student(self, user_id: str) -> Optional[Student]:
        data = self.db.get_student_profile(user_id)
        if not data:
            return None
        student_data = dict(data)
        student_data["user_id"] = user_id
        transcript_rows = self.db.get_student_transcript(student_data["student_id"])
        return Student(student_data, transcript_rows)

    def _load_course(self, code: str) -> Optional[Course]:
        data = self.db.get_course_full_details(code)
        if not data:
            return None
        return Course(data)

    def authenticate(self, user_id: str, password: str):
        user_id = user_id.strip()
        cred = self.db.get_user_credentials(user_id)
        if not cred:
            return None, None

        stored_pw = cred["password"]
        role = cred["role"]

        if not verify_password(password, stored_pw):
            return None, None

        if role == "admin":
            return "admin", "Administrator"
        elif role == "student":
            student = self._load_student(user_id)
            if student:
                self.current_user = student
                return "student", student.name

        return None, None

    def sign_up_student(
        self,
        user_id: str,
        password: str,
        confirm_password: str,
        student_id_str: str,
        name: str,
        email: str,
        program: str
    ):
        if not all([user_id, password, confirm_password, student_id_str,
                    name, email, program]):
            raise ValueError("All fields are mandatory.")

        if password != confirm_password:
            raise ValueError("Passwords do not match.")

        if len(password) < 6:
            raise ValueError("Password must be at least 6 characters.")

        try:
            student_id = int(student_id_str)
        except ValueError:
            raise ValueError("Student ID must be an integer.")

        self.db.create_student_account(
            user_id=user_id,
            password=password,
            student_id=student_id,
            name=name,
            email=email,
            program=program,
            level=""
        )

    def add_course(
        self,
        code: str,
        name: str,
        credits_str: str,
        capacity_str: str,
        lecture_str: str,
        lab_str: str,
        prereqs_str: str,
        day: str,
        start_str: str,
        end_str: str
    ):
        code = code.strip().upper()
        name = name.strip()

        if not all([code, name, credits_str, capacity_str]):
            raise ValueError("Code, name, credits, and capacity are mandatory.")

        try:
            credits = int(credits_str)
            capacity = int(capacity_str)
        except ValueError:
            raise ValueError("Credits and capacity must be integers.")

        if credits <= 0:
            raise ValueError("Credits must be positive.")
        if capacity <= 0:
            raise ValueError("Capacity must be positive.")

        lecture_hours = int(lecture_str) if lecture_str else 0
        lab_hours = int(lab_str) if lab_str else 0

        prereqs_list = [p.strip().upper()
                        for p in prereqs_str.split(",") if p.strip()]

        day = day.strip()
        if day and (not start_str or not end_str):
            raise ValueError("Start and end time are required if day is given.")
        if (start_str and not end_str) or (end_str and not start_str):
            raise ValueError("Both start and end time are required.")
        if start_str and end_str:
            try:
                start_time = int(start_str)
                end_time = int(end_str)
            except ValueError:
                raise ValueError("Start/end time must be integers like 8, 9, 10.")
            if start_time >= end_time:
                raise ValueError("Start time must be before end time.")
        else:
            day = ""
            start_time = None
            end_time = None

        self.db.insert_course_and_related(
            code, name, credits, capacity,
            lecture_hours, lab_hours,
            prereqs_list,
            day, start_time, end_time
        )

        return f"Added course {code} successfully."

    def get_available_courses(self):
        all_summaries = self.db.get_all_course_summaries()
        result = []
        for course_tuple in all_summaries:
            code = course_tuple[0]
            details = self.db.get_course_full_details(code)
            if details:
                cap_str = f"{details['enrollment']}/{details['max_capacity']}"
                prereq_str = ", ".join(details["prerequisites"]) if details["prerequisites"] else "-"
                result.append(
                    (details["course_code"], details["name"], details["credits"], cap_str, prereq_str)
                )
        return result

    def get_my_registered_courses_details(self):
        if not self.current_user:
            return []
        codes = self.db.get_student_registrations(self.current_user.student_id)
        details_list = []
        for code in codes:
            c = self._load_course(code)
            if c:
                details_list.append(
                    (c.code, c.name, c.credits, c.get_schedule_string())
                )
        return details_list

    def get_course_schedule(self, course_code):
        course = self._load_course(course_code)
        if course:
            return course.schedule
        return []

    def validate_single_course(self, course_code: str, current_selection: Dict[str, int]):
        if not self.current_user:
            return False, "Session expired. Please log in again."

        course = self._load_course(course_code)
        if not course:
            return False, "Course not found."

        if course.is_full():
            return False, "Course is full. You will be put on waitlist at finalization."

        missing = [p for p in course.prerequisites
                   if p not in self.current_user.transcript]
        if missing:
            return False, f"Missing prerequisites: {', '.join(missing)}"

        if course_code in self.db.get_student_registrations(self.current_user.student_id):
            return False, "You are already registered in this course."

        existing_codes = self.db.get_student_registrations(self.current_user.student_id)
        new_sched = course.schedule
        for code in existing_codes:
            c = self._load_course(code)
            if not c:
                continue
            for s1 in new_sched:
                for s2 in c.schedule:
                    if s1["day"] == s2["day"]:
                        if s1["start_time"] < s2["end_time"] and s2["start_time"] < s1["end_time"]:
                            return False, f"Time conflict with already registered: {code}"

        for sel_code in current_selection.keys():
            sel_course = self._load_course(sel_code)
            if not sel_course:
                continue
            for s1 in new_sched:
                for s2 in sel_course.schedule:
                    if s1["day"] == s2["day"]:
                        if s1["start_time"] < s2["end_time"] and s2["start_time"] < s1["end_time"]:
                            return False, f"Time conflict with {sel_code}"

        return True, "Valid."

    def register_final(self, course_codes: List[str]):
        if not self.current_user:
            return False, ["Session error. Please log in again."]

        selected_courses = []
        total_credits = 0
        messages = []

        for code in course_codes:
            c = self._load_course(code)
            if not c:
                messages.append(f"{code}: not found (skipped).")
                continue
            selected_courses.append(c)
            total_credits += c.credits

        if not selected_courses:
            return False, ["No valid courses to register."]

        if total_credits > self.current_user.max_credits:
            return False, [f"Total credits {total_credits} exceed max {self.current_user.max_credits}."]
        if total_credits < self.current_user.min_credits:
            return False, [f"Total credits {total_credits} are below minimum {self.current_user.min_credits}."]

        for c in selected_courses:
            fresh = self._load_course(c.code)
            if fresh.is_full():
                self.db.add_to_waitlist(self.current_user.student_id, c.code)
                messages.append(f"{c.code}: course full → added to waitlist.")
                continue

            missing = [p for p in c.prerequisites
                       if p not in self.current_user.transcript]
            if missing:
                messages.append(f"{c.code}: missing prerequisites {', '.join(missing)} (skipped).")
                continue

            existing_codes = self.db.get_student_registrations(self.current_user.student_id)
            conflict_found = False
            for ecode in existing_codes:
                ec = self._load_course(ecode)
                if not ec:
                    continue
                for s1 in c.schedule:
                    for s2 in ec.schedule:
                        if s1["day"] == s2["day"]:
                            if s1["start_time"] < s2["end_time"] and s2["start_time"] < s1["end_time"]:
                                messages.append(f"{c.code}: time conflict with {ecode} (skipped).")
                                conflict_found = True
                                break
                    if conflict_found:
                        break
                if conflict_found:
                    break
            if conflict_found:
                continue

            self.db.register_course(self.current_user.student_id, c.code)
            messages.append(f"{c.code}: registered successfully.")

        any_registered = any("registered successfully" in m for m in messages)
        any_waitlist = any("waitlist" in m for m in messages)
        success_flag = any_registered or any_waitlist

        if not success_flag:
            return False, messages
        return True, messages


# ================================================================
# 4) GUI IMPLEMENTATION (COLORFUL + DELETE BUTTONS)
# ================================================================

class SignupDialog(QDialog):
    def __init__(self, reg_system: RegistrationSystem, parent=None):
        super().__init__(parent)
        self.reg_system = reg_system
        self.setWindowTitle("Create Student Account")
        self.setModal(True)
        layout = QVBoxLayout(self)

        title = QLabel("Create Student Account")
        title.setAlignment(Qt.AlignCenter)
        title.setFont(QFont("Segoe UI", 16, QFont.Bold))
        title.setStyleSheet("color: #3756c5;")
        layout.addWidget(title)

        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet("""
            QFrame#card {
                background-color: rgba(255,255,255,0.95);
                border-radius: 16px;
                border: 1px solid #d3ddf2;
            }
        """)
        card_layout = QVBoxLayout(card)

        form = QFormLayout()
        self.user_id_input = QLineEdit()
        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.Password)
        self.confirm_input = QLineEdit()
        self.confirm_input.setEchoMode(QLineEdit.Password)
        self.student_id_input = QLineEdit()
        self.name_input = QLineEdit()
        self.email_input = QLineEdit()

        self.program_combo = QComboBox()
        self.program_combo.addItems(["Computer Engineering", "Electrical", "General"])

        form.addRow("User ID:", self.user_id_input)
        form.addRow("Password:", self.password_input)
        form.addRow("Confirm Password:", self.confirm_input)
        form.addRow("Student ID:", self.student_id_input)
        form.addRow("Name:", self.name_input)
        form.addRow("Email:", self.email_input)
        form.addRow("Program:", self.program_combo)
        card_layout.addLayout(form)

        self.status = QLabel("")
        self.status.setStyleSheet("color: #e74c3c")
        card_layout.addWidget(self.status)

        btns = QHBoxLayout()
        self.create_btn = QPushButton("Create")
        self.create_btn.setStyleSheet("background-color: #1cc88a;")
        self.close_btn = QPushButton("Cancel")
        self.close_btn.setStyleSheet("background-color: #e0e4f3; color: #333;")
        btns.addStretch()
        btns.addWidget(self.create_btn)
        btns.addWidget(self.close_btn)
        card_layout.addLayout(btns)

        layout.addWidget(card)

        self.create_btn.clicked.connect(self.handle_create)
        self.close_btn.clicked.connect(self.close)

    def handle_create(self):
        try:
            self.reg_system.sign_up_student(
                self.user_id_input.text(),
                self.password_input.text(),
                self.confirm_input.text(),
                self.student_id_input.text(),
                self.name_input.text(),
                self.email_input.text(),
                self.program_combo.currentText(),
            )
            QMessageBox.information(self, "Success", "Account created, you can now log in.")
            self.accept()
        except Exception as e:
            self.status.setText(str(e))


class LoginDialog(QWidget):
    def __init__(self, parent=None, reg_system=None):
        super().__init__(parent)
        self.reg_system = reg_system

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(40, 40, 40, 40)

        self.setStyleSheet("""
            QWidget {
                background: qlineargradient(
                    x1:0, y1:0, x2:1, y2:1,
                    stop:0 #4e73df,
                    stop:0.5 #1cc88a,
                    stop:1 #36b9cc
                );
            }
        """)

        main_layout.addStretch()

        card = QFrame()
        card.setObjectName("loginCard")
        card.setStyleSheet("""
            QFrame#loginCard {
                background-color: rgba(255,255,255,0.96);
                border-radius: 20px;
                padding: 20px;
            }
        """)
        card_layout = QVBoxLayout(card)

        title = QLabel("ECE Course Registration System")
        title.setFont(QFont("Segoe UI", 18, QFont.Bold))
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color: #4e73df;")
        subtitle = QLabel("College of Engineering – KAU")
        subtitle.setAlignment(Qt.AlignCenter)
        subtitle.setStyleSheet("color: #6e707e; font-size: 11pt;")

        card_layout.addWidget(title)
        card_layout.addWidget(subtitle)

        # KAU logo under the title
        logo = QLabel()
        pixmap = QPixmap("kau_logo.png")
        if not pixmap.isNull():
            pixmap = pixmap.scaled(110, 110, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            logo.setPixmap(pixmap)
        logo.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(logo)

        card_layout.addSpacing(10)

        form_layout = QFormLayout()
        self.id_input = QLineEdit()
        self.id_input.setPlaceholderText("User ID (e.g. 1001)")
        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.Password)
        self.password_input.setPlaceholderText("Password")

        form_layout.addRow("ID:", self.id_input)
        form_layout.addRow("Password:", self.password_input)

        card_layout.addLayout(form_layout)

        self.login_btn = QPushButton("Login")
        self.login_btn.setStyleSheet("""
            QPushButton {
                background-color: #4e73df;
                color: white;
                font-weight: bold;
                padding: 8px;
            }
        """)

        self.signup_btn = QPushButton("Create Student Account")
        self.signup_btn.setStyleSheet("""
            QPushButton {
                background-color: #f6c23e;
                color: #374151;
                font-weight: 600;
                padding: 6px;
            }
        """)

        btn_row = QHBoxLayout()
        btn_row.addWidget(self.login_btn)
        btn_row.addWidget(self.signup_btn)
        card_layout.addLayout(btn_row)

        self.feedback = QLabel("")
        self.feedback.setAlignment(Qt.AlignCenter)
        self.feedback.setStyleSheet("color: #e74c3c")
        card_layout.addWidget(self.feedback)

        main_layout.addWidget(card)
        main_layout.addStretch()

        self.login_btn.clicked.connect(self.attempt_login)
        self.signup_btn.clicked.connect(self.open_signup)

    def attempt_login(self):
        uid = self.id_input.text().strip()
        pwd = self.password_input.text()
        role, name = self.reg_system.authenticate(uid, pwd)
        if role:
            self.feedback.setText("")
            self.parent().parent().switch_to_dashboard(role, name)
        else:
            self.feedback.setText("Invalid ID or password.")

    def open_signup(self):
        dlg = SignupDialog(self.reg_system, self)
        dlg.exec_()


class AdminDashboard(QWidget):
    def __init__(self, parent=None, reg_system=None):
        super().__init__(parent)
        self.reg_system = reg_system
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)

        header = QHBoxLayout()
        title = QLabel("Admin Dashboard")
        title.setFont(QFont("Segoe UI", 20, QFont.Bold))
        title.setStyleSheet("color: #4e73df;")
        header.addWidget(title)

        header.addStretch()
        logout = QPushButton("Logout")
        logout.setStyleSheet("background-color: #e74c3c;")
        logout.clicked.connect(lambda: self.parent().parent().switch_to_login())
        header.addWidget(logout)
        layout.addLayout(header)

        layout.addSpacing(5)
        layout.addWidget(self._section_label("Add / Edit Course"))

        card = QFrame()
        card.setObjectName("adminCard")
        card.setStyleSheet("""
            QFrame#adminCard {
                background-color: #ffffff;
                border-radius: 16px;
                border: 1px solid #d1d9ec;
            }
        """)
        card_layout = QVBoxLayout(card)

        form = QFormLayout()
        self.inputs = {
            "code": QLineEdit(),
            "name": QLineEdit(),
            "cred": QLineEdit(),
            "cap": QLineEdit(),
            "lecture": QLineEdit(),
            "lab": QLineEdit(),
            "pre": QLineEdit(),
            "day": QLineEdit(),
            "start": QLineEdit(),
            "end": QLineEdit(),
        }

        self.inputs["day"].setPlaceholderText("Sun, Mon, Tue, Wed, Thu")
        self.inputs["start"].setPlaceholderText("e.g. 8")
        self.inputs["end"].setPlaceholderText("e.g. 9")

        form.addRow("Code:", self.inputs["code"])
        form.addRow("Name:", self.inputs["name"])
        form.addRow("Credits:", self.inputs["cred"])
        form.addRow("Capacity:", self.inputs["cap"])
        form.addRow("Lecture Hours:", self.inputs["lecture"])
        form.addRow("Lab Hours:", self.inputs["lab"])
        form.addRow("Prereqs (comma separated):", self.inputs["pre"])
        form.addRow("Day (optional):", self.inputs["day"])
        form.addRow("Start Time (8–15):", self.inputs["start"])
        form.addRow("End Time (8–15):", self.inputs["end"])

        card_layout.addLayout(form)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("Save Course")
        add_btn.setStyleSheet("background-color: #1cc88a;")
        stats_btn = QPushButton("Show Course Stats")
        stats_btn.setStyleSheet("background-color: #36b9cc;")
        add_btn.clicked.connect(self.add_course)
        stats_btn.clicked.connect(self.show_stats)
        btn_row.addStretch()
        btn_row.addWidget(add_btn)
        btn_row.addWidget(stats_btn)
        card_layout.addLayout(btn_row)

        self.msg_label = QLabel("")
        card_layout.addWidget(self.msg_label)

        layout.addWidget(card)

        layout.addSpacing(10)
        layout.addWidget(self._section_label("All Courses"))

        # Now with Delete column
        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels(
            ["Code", "Name", "Credits", "Capacity", "Lec", "Lab", "Delete"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f8f9fc;
                border-radius: 12px;
                border: 1px solid #d1d9ec;
            }
        """)
        layout.addWidget(self.table)

    def _section_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("color:#6e707e; font-weight:600; margin-top:8px;")
        return lbl

    def load_courses(self):
        courses = self.reg_system.db.get_all_course_summaries()
        self.table.setRowCount(len(courses))
        for r, row in enumerate(courses):
            # row: (code, name, credits, cap, lec, lab)
            for c in range(6):
                item = QTableWidgetItem(str(row[c]))
                self.table.setItem(r, c, item)

            # Delete button 'X'
            code = row[0]
            btn = QPushButton("X")
            btn.setStyleSheet("background-color:#e74c3c; color:white; font-weight:bold;")
            btn.clicked.connect(lambda ch, cc=code: self.delete_course(cc))
            self.table.setCellWidget(r, 6, btn)

    def add_course(self):
        try:
            msg = self.reg_system.add_course(
                self.inputs["code"].text(),
                self.inputs["name"].text(),
                self.inputs["cred"].text(),
                self.inputs["cap"].text(),
                self.inputs["lecture"].text(),
                self.inputs["lab"].text(),
                self.inputs["pre"].text(),
                self.inputs["day"].text(),
                self.inputs["start"].text(),
                self.inputs["end"].text(),
            )
            self.msg_label.setText(msg)
            self.msg_label.setStyleSheet("color: #1cc88a; font-weight:600;")
            self.load_courses()
        except Exception as e:
            self.msg_label.setText(str(e))
            self.msg_label.setStyleSheet("color: #e74c3c;")

    def delete_course(self, course_code: str):
        reply = QMessageBox.question(
            self,
            "Delete Course",
            f"Are you sure you want to delete course {course_code} from the system?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.reg_system.db.delete_course_everywhere(course_code)
            self.msg_label.setText(f"Deleted course {course_code}.")
            self.msg_label.setStyleSheet("color: #e74c3c; font-weight:600;")
            self.load_courses()

    def show_stats(self):
        stats = self.reg_system.db.get_course_stats()
        if not stats:
            QMessageBox.information(self, "Stats", "No courses found.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("Course Enrollment Stats")
        v = QVBoxLayout(dlg)

        title = QLabel("Course Enrollment Stats")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 14pt; font-weight:600; color:#4e73df;")
        v.addWidget(title)

        table = QTableWidget()
        table.setColumnCount(5)
        table.setHorizontalHeaderLabels(
            ["Code", "Name", "Enrolled", "Capacity", "Fill %"]
        )
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setAlternatingRowColors(True)
        table.setRowCount(len(stats))
        for r, (code, name, enr, cap, fill) in enumerate(stats):
            table.setItem(r, 0, QTableWidgetItem(code))
            table.setItem(r, 1, QTableWidgetItem(name))
            table.setItem(r, 2, QTableWidgetItem(str(enr)))
            table.setItem(r, 3, QTableWidgetItem(str(cap)))
            table.setItem(r, 4, QTableWidgetItem(str(fill)))
        v.addWidget(table)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        v.addWidget(close_btn)
        dlg.resize(600, 400)
        dlg.exec_()


class StudentDashboard(QWidget):
    def __init__(self, parent=None, reg_system=None, student_name="Student"):
        super().__init__(parent)
        self.reg_system = reg_system
        self.student_name = student_name
        self.selected_courses: Dict[str, int] = {}
        self.selected_credits = 0

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)

        header = QHBoxLayout()
        header_frame = QFrame()
        header_frame.setObjectName("studentHeader")
        header_frame.setStyleSheet("""
            QFrame#studentHeader {
                background-color: #4e73df;
                border-radius: 14px;
                padding: 10px;
            }
        """)
        header_inner = QHBoxLayout(header_frame)

        self.welcome_label = QLabel(f"Welcome, {self.student_name}")
        self.welcome_label.setStyleSheet("color:white; font-size:16pt; font-weight:bold;")
        header_inner.addWidget(self.welcome_label)
        header_inner.addStretch()

        transcript_btn = QPushButton("Transcript")
        transcript_btn.setStyleSheet("background-color:#1cc88a;")
        transcript_btn.clicked.connect(self.show_transcript)
        header_inner.addWidget(transcript_btn)

        logout = QPushButton("Logout")
        logout.setStyleSheet("background-color:#e74c3c;")
        logout.clicked.connect(lambda: self.parent().parent().switch_to_login())
        header_inner.addWidget(logout)

        header.addWidget(header_frame)
        main_layout.addLayout(header)

        self.credit_info = QLabel("Allowed credits per semester: 12–18")
        self.credit_info.setStyleSheet("color:#6e707e; margin-top:6px;")
        main_layout.addWidget(self.credit_info)

        splitter = QHBoxLayout()

        # LEFT PANEL
        left_panel = QVBoxLayout()
        left_title = QLabel("Available Courses")
        left_title.setStyleSheet("font-size:13pt; font-weight:600; color:#4e73df;")
        left_panel.addWidget(left_title)

        self.avail_table = QTableWidget()
        self.avail_table.setColumnCount(5)
        self.avail_table.setHorizontalHeaderLabels(
            ["Code", "Name", "Credits", "Capacity", "Action"]
        )
        self.avail_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.avail_table.setAlternatingRowColors(True)
        self.avail_table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f8f9fc;
                border-radius: 12px;
                border: 1px solid #d1d9ec;
            }
        """)
        left_panel.addWidget(self.avail_table)
        splitter.addLayout(left_panel, 1)

        # RIGHT PANEL
        right_panel = QVBoxLayout()

        tt_title = QLabel("Your Weekly Timetable")
        tt_title.setStyleSheet("font-size:13pt; font-weight:600; color:#4e73df;")
        right_panel.addWidget(tt_title)

        self.timetable = QTableWidget()
        self._setup_timetable()
        self.timetable.setMinimumHeight(200)
        self.timetable.setAlternatingRowColors(True)
        self.timetable.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f8f9fc;
                border-radius: 12px;
                border: 1px solid #d1d9ec;
            }
        """)
        right_panel.addWidget(self.timetable)

        reg_title = QLabel("Currently Registered Courses")
        reg_title.setStyleSheet("font-size:13pt; font-weight:600; color:#4e73df;")
        right_panel.addWidget(reg_title)

        # Now with Drop button column
        self.registered_table = QTableWidget()
        self.registered_table.setColumnCount(5)
        self.registered_table.setHorizontalHeaderLabels(
            ["Code", "Name", "Credits", "Time", "Drop"]
        )
        self.registered_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.registered_table.setMinimumHeight(220)
        self.registered_table.setAlternatingRowColors(True)
        self.registered_table.setStyleSheet("""
            QTableWidget {
                background-color: #ffffff;
                alternate-background-color: #f1f3fb;
                border-radius: 12px;
                border: 1px solid #d1d9ec;
            }
        """)
        right_panel.addWidget(self.registered_table)

        self.status_label = QLabel("Select courses to start building your schedule ✨")
        self.status_label.setStyleSheet(
            "border: 1px dashed #36b9cc; padding: 6px; color:#374151; border-radius:10px;"
        )
        right_panel.addWidget(self.status_label)

        self.finalize_btn = QPushButton("Finalize Registration (0 Credits)")
        self.finalize_btn.setStyleSheet("""
            QPushButton {
                background-color: #f6c23e;
                color: #374151;
                font-weight: bold;
                padding: 8px;
            }
        """)
        self.finalize_btn.clicked.connect(self.finalize)
        right_panel.addWidget(self.finalize_btn)

        splitter.addLayout(right_panel, 1)
        main_layout.addLayout(splitter)

    def _setup_timetable(self):
        days = ["Time", "Sun", "Mon", "Tue", "Wed", "Thu"]
        times = [f"{h}:00" for h in range(8, 16)]
        self.timetable.setRowCount(len(times))
        self.timetable.setColumnCount(len(days))
        self.timetable.setHorizontalHeaderLabels(days)
        self.timetable.verticalHeader().setVisible(False)
        self.timetable.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for i, t in enumerate(times):
            item = QTableWidgetItem(t)
            item.setFlags(Qt.ItemIsEnabled)
            self.timetable.setItem(i, 0, item)

    def update_welcome_name(self, name):
        self.welcome_label.setText(f"Welcome, {name}")

    def load_available_courses(self):
        courses = self.reg_system.get_available_courses()
        self.avail_table.setRowCount(len(courses))
        for r, data in enumerate(courses):
            code, name, cred, cap, _ = data
            cred_int = int(cred)
            self.avail_table.setItem(r, 0, QTableWidgetItem(code))
            self.avail_table.setItem(r, 1, QTableWidgetItem(name))
            self.avail_table.setItem(r, 2, QTableWidgetItem(str(cred_int)))
            self.avail_table.setItem(r, 3, QTableWidgetItem(cap))

            btn = QPushButton("Add")
            if code in self.selected_courses:
                btn.setText("Drop")
                btn.setStyleSheet("background-color: #f6c23e; color:#374151;")
            else:
                btn.setStyleSheet("background-color: #36b9cc; color: white;")
            btn.clicked.connect(
                lambda ch, c=code, cr=cred_int, b=btn: self.handle_selection(c, cr, b)
            )
            self.avail_table.setCellWidget(r, 4, btn)

        self.load_registered_courses()

    def load_registered_courses(self):
        reg_list = self.reg_system.get_my_registered_courses_details()
        self.registered_table.setRowCount(len(reg_list))
        for r, (code, name, cred, sched) in enumerate(reg_list):
            self.registered_table.setItem(r, 0, QTableWidgetItem(code))
            self.registered_table.setItem(r, 1, QTableWidgetItem(name))
            self.registered_table.setItem(r, 2, QTableWidgetItem(str(cred)))
            self.registered_table.setItem(r, 3, QTableWidgetItem(sched))
            for c in range(4):
                item = self.registered_table.item(r, c)
                if item:
                    item.setBackground(QColor(240, 255, 240))

            # Drop button 'X' for student
            btn = QPushButton("X")
            btn.setStyleSheet("background-color:#e74c3c; color:white; font-weight:bold;")
            btn.clicked.connect(lambda ch, cc=code: self.drop_registered_course(cc))
            self.registered_table.setCellWidget(r, 4, btn)

    def handle_selection(self, code, credits, btn):
        if code in self.selected_courses:
            del self.selected_courses[code]
            self.selected_credits -= credits
            btn.setText("Add")
            btn.setStyleSheet("background-color: #36b9cc; color: white;")
            self.status_label.setText(f"Removed {code}")
            self.status_label.setStyleSheet(
                "border: 1px dashed #36b9cc; padding: 6px; color:#374151; border-radius:10px;"
            )
            self.update_timetable_visual(code, False)
        else:
            valid, msg = self.reg_system.validate_single_course(code, self.selected_courses)
            if not valid:
                self.status_label.setText("Error: " + msg)
                self.status_label.setStyleSheet(
                    "border: 1px solid #e74c3c; padding: 6px; color:#e74c3c; border-radius:10px;"
                )
                return

            self.selected_courses[code] = credits
            self.selected_credits += credits
            btn.setText("Drop")
            btn.setStyleSheet("background-color: #f6c23e; color:#374151;")
            self.status_label.setText(f"Added {code} ({self.selected_credits} credits)")
            self.status_label.setStyleSheet(
                "border: 1px solid #1cc88a; padding: 6px; color:#155724; border-radius:10px;"
            )
            self.update_timetable_visual(code, True)

        self.finalize_btn.setText(
            f"Finalize Registration ({self.selected_credits} Credits)"
        )

    def update_timetable_visual(self, code, is_adding):
        schedule = self.reg_system.get_course_schedule(code)
        if not schedule:
            return

        day_map = {"Sun": 1, "Mon": 2, "Tue": 3, "Wed": 4, "Thu": 5}
        for slot in schedule:
            day_str = slot["day"]
            start = slot["start_time"]
            row_idx = start - 8
            col_idx = day_map.get(day_str, -1)
            if 0 <= row_idx < self.timetable.rowCount() and col_idx != -1:
                if is_adding:
                    item = QTableWidgetItem(code)
                    item.setBackground(QColor(173, 216, 230))
                    self.timetable.setItem(row_idx, col_idx, item)
                else:
                    self.timetable.setItem(row_idx, col_idx, QTableWidgetItem(""))

    def finalize(self):
        if not self.selected_courses:
            QMessageBox.warning(self, "Empty", "Select at least one course first.")
            return

        success, msgs = self.reg_system.register_final(
            list(self.selected_courses.keys())
        )
        if success:
            QMessageBox.information(self, "Result", "\n".join(msgs))
            self.selected_courses.clear()
            self.selected_credits = 0
            self.finalize_btn.setText("Finalize Registration (0 Credits)")
            self.status_label.setText("Registration process finished ✅")
            self.status_label.setStyleSheet(
                "border: 1px solid #1cc88a; padding: 6px; color:#155724; border-radius:10px;"
            )
            self.timetable.clearContents()
            self._setup_timetable()
            self.reg_system.current_user = self.reg_system.current_user
            self.load_available_courses()
        else:
            QMessageBox.critical(self, "Failed", "\n".join(msgs))

    def drop_registered_course(self, course_code: str):
        """Student drops a course from their registered list."""
        if not self.reg_system.current_user:
            return
        sid = self.reg_system.current_user.student_id
        self.reg_system.db.drop_student_course(sid, course_code)
        self.status_label.setText(f"Dropped {course_code} from your registered courses.")
        self.status_label.setStyleSheet(
            "border: 1px solid #e74c3c; padding: 6px; color:#e74c3c; border-radius:10px;"
        )
        # Reload tables to reflect changes
        self.load_available_courses()

    def show_transcript(self):
        if not self.reg_system.current_user:
            return
        rows = self.reg_system.current_user.transcript_rows
        dlg = QDialog(self)
        dlg.setWindowTitle("Transcript")
        v = QVBoxLayout(dlg)
        title = QLabel("Transcript")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 14pt; font-weight:600; color:#4e73df;")
        v.addWidget(title)

        table = QTableWidget()
        table.setColumnCount(2)
        table.setHorizontalHeaderLabels(["Course Code", "Grade"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            table.setItem(i, 0, QTableWidgetItem(row["course_code"]))
            table.setItem(i, 1, QTableWidgetItem(row["grade"]))
        v.addWidget(table)
        btn = QPushButton("Close")
        btn.clicked.connect(dlg.accept)
        v.addWidget(btn)
        dlg.resize(400, 300)
        dlg.exec_()


class MainWindow(QMainWindow):
    def __init__(self, reg_system):
        super().__init__()
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.reg = reg_system
        self.resize(1200, 850)

        self.login = LoginDialog(self.stack, self.reg)
        self.student = StudentDashboard(self.stack, self.reg)
        self.admin = AdminDashboard(self.stack, self.reg)

        self.stack.addWidget(self.login)   # index 0
        self.stack.addWidget(self.student) # index 1
        self.stack.addWidget(self.admin)   # index 2

        self.switch_to_login()

    def switch_to_login(self):
        self.stack.setCurrentIndex(0)
        self.setWindowTitle("ECE Registration - Login")

    def switch_to_dashboard(self, role, name):
        if role == "admin":
            self.admin.load_courses()
            self.stack.setCurrentIndex(2)
            self.setWindowTitle("Admin Dashboard")
        else:
            # Reload student data to keep transcript/regs fresh
            self.reg.current_user = self.reg._load_student(self.reg.current_user.user_id)
            self.student.update_welcome_name(name)
            self.student.load_available_courses()
            self.stack.setCurrentIndex(1)
            self.setWindowTitle(f"Student Dashboard | {name}")


class MainApp:
    def __init__(self):
        self.db_manager = DatabaseManager()
        self.reg_system = RegistrationSystem(self.db_manager)

        self.app = QApplication(sys.argv)

        self.app.setStyleSheet("""
            QWidget {
                font-family: "Segoe UI";
                font-size: 11pt;
            }
            QMainWindow {
                background-color: #f5f7fb;
            }
            QDialog {
                background-color: #f5f7fb;
            }
            QPushButton {
                border-radius: 8px;
                padding: 6px 10px;
            }
            QPushButton:hover {
                opacity: 0.9;
            }
            QLineEdit, QComboBox {
                background: #ffffff;
                border: 1px solid #cbd3e3;
                border-radius: 6px;
                padding: 4px 6px;
            }
            QLineEdit:focus, QComboBox:focus {
                border: 1px solid #4e73df;
            }
            QHeaderView::section {
                background-color: #4e73df;
                color: white;
                font-weight: 600;
                border: none;
                padding: 4px;
            }
        """)

        self.seed_initial_data()
        self.main_window = MainWindow(self.reg_system)
        self.main_window.show()

    def seed_initial_data(self):
        # Users
        users = [
            ("admin", hash_password("admin123"), "admin"),
            ("1001", hash_password("student123"), "student"),
            ("1002", hash_password("student123"), "student"),
            ("1003", hash_password("student123"), "student"),
        ]
        for u in users:
            self.db_manager.cur.execute(
                "INSERT OR IGNORE INTO users (user_id, password, role) VALUES (?, ?, ?)",
                u,
            )

        # Students
        self.db_manager.cur.execute("""
            INSERT OR IGNORE INTO students
            (student_id, user_id, name, email, program, level)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (1001, "1001", "Alice", "alice@example.com", "Computer Engineering", ""))

        self.db_manager.cur.execute("""
            INSERT OR IGNORE INTO students
            (student_id, user_id, name, email, program, level)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (1002, "1002", "Bob", "bob@example.com", "Computer Engineering", ""))

        self.db_manager.cur.execute("""
            INSERT OR IGNORE INTO students
            (student_id, user_id, name, email, program, level)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (1003, "1003", "Sarah", "sarah@example.com", "Computer Engineering", ""))

        # REQUIRED COURSES
        courses = [
            ("MATH204", "Differential Equations", 3, 50, 3, 0),
            ("ARAB201", "Arabic Language Skills", 2, 50, 2, 0),
            ("ISLS301", "Islamic Culture", 2, 50, 2, 0),
            ("EE202", "Circuits II", 3, 50, 3, 0),
            ("EE250", "Signals and Systems", 3, 50, 3, 0),
            ("EE251", "Signals and Systems Lab", 1, 25, 0, 3),
        ]
        for c in courses:
            self.db_manager.cur.execute("""
                INSERT OR IGNORE INTO courses
                (course_code, name, credits, max_capacity, lecture_hours, lab_hours)
                VALUES (?, ?, ?, ?, ?, ?)
            """, c)

        # Example schedules
        schedules = [
            ("MATH204", "Sun", 8, 9),
            ("MATH204", "Tue", 8, 9),
            ("ARAB201", "Sun", 9, 10),
            ("ISLS301", "Mon", 8, 9),
            ("EE202", "Mon", 10, 11),
            ("EE202", "Wed", 10, 11),
            ("EE250", "Tue", 10, 11),
            ("EE251", "Thu", 8, 10),
        ]
        for s in schedules:
            self.db_manager.cur.execute("""
                INSERT OR IGNORE INTO schedules
                (course_code, day, start_time, end_time)
                VALUES (?, ?, ?, ?)
            """, s)

        # Example prerequisite: EE250 requires MATH204
        self.db_manager.cur.execute("""
            INSERT OR IGNORE INTO prerequisites (course_code, prereq_code)
            VALUES (?, ?)
        """, ("EE250", "MATH204"))

        # Example transcript: Alice already completed MATH204
        self.db_manager.cur.execute("""
            INSERT OR IGNORE INTO transcripts (student_id, course_code, grade)
            VALUES (?, ?, ?)
        """, (1001, "MATH204", "A"))

        self.db_manager.conn.commit()

    def exec(self):
        sys.exit(self.app.exec_())


if __name__ == "__main__":
    app_runner = MainApp()
    app_runner.exec()
