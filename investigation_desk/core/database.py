import sqlite3
import hashlib
import json
import os
from datetime import datetime


def row_to_dict(cursor, row):
    """Convert a SQLite row to a dictionary."""
    if row is None:
        return None
    cols = [desc[0] for desc in cursor.description]
    return dict(zip(cols, row))


class EvidenceDatabase:
    """SQLite-based database for case management, evidence, and audit trail."""
    
    def __init__(self, db_path: str = "investigation.db"):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._create_tables()
    
    def _create_tables(self):
        """Create all necessary tables."""
        cursor = self.conn.cursor()
        
        # Users table (IO and Administrator roles)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                role TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Cases table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_by INTEGER,
                status TEXT DEFAULT 'active',
                case_number TEXT UNIQUE
            )
        """)
        
        # Evidence table - tracks case files with SHA-256 hashes
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS evidence (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER,
                filename TEXT NOT NULL,
                original_path TEXT NOT NULL,
                sha256_hash TEXT NOT NULL,
                file_size INTEGER,
                file_type TEXT,
                ocr_text TEXT,
                linked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                evidence_id TEXT UNIQUE,
                notes TEXT
            )
        """)
        
        # Audit trail table - logs all actions
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS audit_trail (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                user_id INTEGER,
                action TEXT NOT NULL,
                target_type TEXT NOT NULL,
                target_id INTEGER,
                details TEXT,
                ip_address TEXT
            )
        """)
        
        # Legal provisions table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS legal_provisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provision_code TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                category TEXT,
                source TEXT,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Case-evidence linking (many-to-many via junction table)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS case_evidence (
                case_id INTEGER,
                evidence_id INTEGER,
                linked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (case_id, evidence_id)
            )
        """)
        
        # Cross-case correlation identifiers
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS correlation_identifiers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                identifier_type TEXT NOT NULL,
                identifier_value TEXT NOT NULL,
                associated_case_id INTEGER,
                relevance_score REAL DEFAULT 0.0,
                discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Generated reports
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS generated_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER,
                report_type TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT,
                generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                generator_user INTEGER
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        self.conn.commit()
        print(f"Database initialized: {self.db_path}")
    
    def insert_audit(self, user_id: int, action: str, target_type: str, target_id: int = None, details: str = None, ip_address: str = None):
        """Insert an audit trail entry."""
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT INTO audit_trail (user_id, action, target_type, target_id, details, ip_address) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, action, target_type, target_id, details, ip_address)
        )
        self.conn.commit()
    
    def compute_file_hash(self, file_path: str) -> str:
        """Compute SHA-256 hash of a file."""
        sha256 = hashlib.sha256()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(8192), b''):
                sha256.update(chunk)
        return sha256.hexdigest()
    
    # --- User methods ---
    def create_user(self, username: str, role: str) -> int:
        cursor = self.conn.cursor()
        cursor.execute("INSERT INTO users (username, role) VALUES (?, ?)", (username, role))
        self.conn.commit()
        return cursor.lastrowid
    
    def get_user(self, username: str) -> dict:
        cursor = self.conn.cursor()
        cursor.execute("SELECT id, username, role, created_at FROM users WHERE username = ?", (username,))
        return row_to_dict(cursor, cursor.fetchone())
    
    def get_user_by_id(self, user_id: int) -> dict:
        cursor = self.conn.cursor()
        cursor.execute("SELECT id, username, role, created_at FROM users WHERE id = ?", (user_id,))
        return row_to_dict(cursor, cursor.fetchone())
    
    # --- Case methods ---
    def create_case(self, name: str, description: str = None, created_by: int = None, case_number: str = None) -> int:
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT INTO cases (name, description, created_by, case_number) VALUES (?, ?, ?, ?)",
            (name, description, created_by, case_number)
        )
        self.conn.commit()
        return cursor.lastrowid
    
    def get_case(self, case_id: int) -> dict:
        cursor = self.conn.cursor()
        cursor.execute("""SELECT c.id, c.name, c.description, c.created_at, c.status, c.case_number,
                          u.username as created_by_name FROM cases c LEFT JOIN users u ON c.created_by = u.id WHERE c.id = ?""", (case_id,))
        return row_to_dict(cursor, cursor.fetchone())
    
    def get_cases(self) -> list:
        cursor = self.conn.cursor()
        cursor.execute("""SELECT c.id, c.name, c.description, c.created_at, c.status, c.case_number,
                          u.username as created_by_name FROM cases c LEFT JOIN users u ON c.created_by = u.id ORDER BY c.created_at DESC""")
        return [row_to_dict(cursor, row) for row in cursor.fetchall()]
    
    def update_case_status(self, case_id: int, status: str) -> bool:
        cursor = self.conn.cursor()
        try:
            cursor.execute("UPDATE cases SET status = ? WHERE id = ?", (status, case_id))
            self.conn.commit()
            return cursor.rowcount > 0
        except Exception as e:
            print(f"Error updating case status: {e}")
            return False
    
    # --- Evidence methods ---
    def add_evidence(self, case_id: int, filename: str, original_path: str, evidence_id: str = None, 
                     notes: str = None, user_id: int = None) -> int:
        """Add evidence file with SHA-256 hash. Returns evidence id."""
        sha256 = self.compute_file_hash(original_path) if original_path else ""
        
        cursor = self.conn.cursor()
        cursor.execute(
            """INSERT INTO evidence (case_id, filename, original_path, sha256_hash, file_type, evidence_id, notes, linked_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
            (case_id, filename, original_path, sha256, None, evidence_id, notes)
        )
        evidence_id_db = cursor.lastrowid
        
        # Link evidence to case
        cursor.execute("INSERT INTO case_evidence (case_id, evidence_id) VALUES (?, ?)", (case_id, evidence_id_db))
        
        # Audit
        if user_id:
            self.insert_audit(user_id, 'evidence_added', 'evidence', evidence_id_db, f"File: {filename}")
        
        self.conn.commit()
        return evidence_id_db
    
    def get_evidence(self, evidence_id: int) -> dict:
        cursor = self.conn.cursor()
        cursor.execute("""SELECT e.*, c.name as case_name FROM evidence e LEFT JOIN cases c ON e.case_id = c.id WHERE e.id = ?""", (evidence_id,))
        return row_to_dict(cursor, cursor.fetchone())
    
    def get_evidence_by_case(self, case_id: int) -> list:
        cursor = self.conn.cursor()
        cursor.execute("""SELECT e.*, c.name as case_name FROM evidence e LEFT JOIN cases c ON e.case_id = c.id WHERE e.case_id = ? ORDER BY e.linked_at DESC""", (case_id,))
        return [row_to_dict(cursor, row) for row in cursor.fetchall()]
    
    def update_ocr_text(self, evidence_id: int, ocr_text: str):
        cursor = self.conn.cursor()
        cursor.execute("UPDATE evidence SET ocr_text = ? WHERE id = ?", (ocr_text, evidence_id))
        self.conn.commit()
    
    # --- Legal provisions methods ---
    def add_legal_provision(self, provision_code: str, title: str, description: str = None, category: str = None, source: str = None) -> int:
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT INTO legal_provisions (provision_code, title, description, category, source, is_active) VALUES (?, ?, ?, ?, ?, TRUE)",
            (provision_code, title, description, category, source)
        )
        self.conn.commit()
        return cursor.lastrowid
    
    def get_legal_provision(self, provision_code: str) -> dict:
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM legal_provisions WHERE provision_code = ? AND is_active = TRUE", (provision_code,))
        return row_to_dict(cursor, cursor.fetchone())
    
    def get_all_legal_provisions(self) -> list:
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM legal_provisions WHERE is_active = TRUE ORDER BY provision_code")
        return [row_to_dict(cursor, row) for row in cursor.fetchall()]
    
    # --- Correlation identifiers ---
    def add_correlation_identifier(self, identifier_type: str, identifier_value: str, associated_case_id: int = None, relevance_score: float = 0.0) -> int:
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT INTO correlation_identifiers (identifier_type, identifier_value, associated_case_id, relevance_score) VALUES (?, ?, ?, ?)",
            (identifier_type, identifier_value, associated_case_id, relevance_score)
        )
        self.conn.commit()
        return cursor.lastrowid
    
    def get_correlation_identifiers(self, identifier_type: str = None) -> list:
        cursor = self.conn.cursor()
        if identifier_type:
            cursor.execute("SELECT * FROM correlation_identifiers WHERE identifier_type = ? ORDER BY relevance_score DESC", (identifier_type,))
        else:
            cursor.execute("SELECT * FROM correlation_identifiers ORDER BY relevance_score DESC")
        return [row_to_dict(cursor, row) for row in cursor.fetchall()]
    
    # --- Generated reports ---
    def add_generated_report(self, case_id: int, report_type: str, title: str, content: str = None, generator_user: int = None) -> int:
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT INTO generated_reports (case_id, report_type, title, content, generated_at, generator_user) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, ?)",
            (case_id, report_type, title, content, generator_user)
        )
        self.conn.commit()
        return cursor.lastrowid
    
    def get_generated_reports(self, case_id: int = None) -> list:
        cursor = self.conn.cursor()
        if case_id:
            cursor.execute("SELECT * FROM generated_reports WHERE case_id = ? ORDER BY generated_at DESC", (case_id,))
        else:
            cursor.execute("SELECT * FROM generated_reports ORDER BY generated_at DESC")
        return [row_to_dict(cursor, row) for row in cursor.fetchall()]
    
    # --- Chat history ---
    def add_chat_message(self, case_id: int, role: str, content: str):
        self.conn.execute("INSERT INTO chat_messages (case_id, role, content) VALUES (?, ?, ?)",
                          (case_id, role, content))
        self.conn.commit()

    def get_chat(self, case_id: int) -> list:
        rows = self.conn.execute(
            "SELECT role, content FROM chat_messages WHERE case_id = ? ORDER BY id", (case_id,))
        return [{"role": r, "content": c} for r, c in rows]

    def close(self):
        self.conn.close()