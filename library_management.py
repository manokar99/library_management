"""
Library Management System
-------------------------
A console-based, menu-driven Library Management System built with Python and SQLite.

Features:
  * Manage books (add, view, search, update, delete)
  * Manage members (register, view)
  * Issue & return books with overdue fine calculation
  * Persistent storage using SQLite
  * Object-Oriented design with exception handling

Run:
    python library_management.py
"""

import sqlite3
import os
from datetime import datetime, date
from typing import Optional, List, Tuple

DB_FILE = "library.db"
FINE_PER_DAY = 5.0          # currency units per overdue day
LOAN_PERIOD_DAYS = 14       # default borrowing period


# ---------------------------------------------------------------------------
# Database layer
# ---------------------------------------------------------------------------
class Database:
    """Thin wrapper around sqlite3 that creates the schema on first use."""

    def __init__(self, db_file: str = DB_FILE) -> None:
        self.conn = sqlite3.connect(db_file)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._create_tables()

    def _create_tables(self) -> None:
        c = self.conn.cursor()
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS books (
                book_id   INTEGER PRIMARY KEY,
                title     TEXT NOT NULL,
                author    TEXT NOT NULL,
                category  TEXT,
                quantity  INTEGER NOT NULL CHECK (quantity >= 0)
            );

            CREATE TABLE IF NOT EXISTS members (
                member_id INTEGER PRIMARY KEY,
                name      TEXT NOT NULL,
                contact   TEXT,
                email     TEXT
            );

            CREATE TABLE IF NOT EXISTS issues (
                issue_id    INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id     INTEGER NOT NULL,
                member_id   INTEGER NOT NULL,
                issue_date  TEXT NOT NULL,
                due_date    TEXT NOT NULL,
                return_date TEXT,
                fine        REAL DEFAULT 0,
                FOREIGN KEY (book_id)   REFERENCES books(book_id),
                FOREIGN KEY (member_id) REFERENCES members(member_id)
            );
            """
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


# ---------------------------------------------------------------------------
# Domain models
# ---------------------------------------------------------------------------
class Book:
    def __init__(self, book_id: int, title: str, author: str,
                 category: str, quantity: int) -> None:
        self.book_id = book_id
        self.title = title
        self.author = author
        self.category = category
        self.quantity = quantity

    def __str__(self) -> str:
        return (f"[{self.book_id}] {self.title} — {self.author} "
                f"({self.category}) | Qty: {self.quantity}")


class Member:
    def __init__(self, member_id: int, name: str,
                 contact: str, email: str) -> None:
        self.member_id = member_id
        self.name = name
        self.contact = contact
        self.email = email

    def __str__(self) -> str:
        return (f"[{self.member_id}] {self.name} | "
                f"Contact: {self.contact} | Email: {self.email}")


# ---------------------------------------------------------------------------
# Service classes
# ---------------------------------------------------------------------------
class BookService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(self, book: Book) -> None:
        try:
            self.db.conn.execute(
                "INSERT INTO books VALUES (?, ?, ?, ?, ?)",
                (book.book_id, book.title, book.author,
                 book.category, book.quantity),
            )
            self.db.conn.commit()
            print(f"✓ Book '{book.title}' added successfully.")
        except sqlite3.IntegrityError:
            raise ValueError(f"Book ID {book.book_id} already exists.")

    def view_all(self) -> List[Book]:
        rows = self.db.conn.execute("SELECT * FROM books ORDER BY book_id").fetchall()
        return [Book(*r) for r in rows]

    def search(self, term: str) -> List[Book]:
        like = f"%{term}%"
        rows = self.db.conn.execute(
            """SELECT * FROM books
               WHERE CAST(book_id AS TEXT) = ?
                  OR title  LIKE ?
                  OR author LIKE ?""",
            (term, like, like),
        ).fetchall()
        return [Book(*r) for r in rows]

    def update(self, book_id: int, **fields) -> None:
        allowed = {"title", "author", "category", "quantity"}
        updates = {k: v for k, v in fields.items() if k in allowed and v not in (None, "")}
        if not updates:
            raise ValueError("Nothing to update.")
        sets = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [book_id]
        cur = self.db.conn.execute(f"UPDATE books SET {sets} WHERE book_id = ?", values)
        if cur.rowcount == 0:
            raise ValueError(f"Book ID {book_id} not found.")
        self.db.conn.commit()
        print("✓ Book updated.")

    def delete(self, book_id: int) -> None:
        cur = self.db.conn.execute("DELETE FROM books WHERE book_id = ?", (book_id,))
        if cur.rowcount == 0:
            raise ValueError(f"Book ID {book_id} not found.")
        self.db.conn.commit()
        print("✓ Book deleted.")

    def get(self, book_id: int) -> Optional[Book]:
        row = self.db.conn.execute(
            "SELECT * FROM books WHERE book_id = ?", (book_id,)
        ).fetchone()
        return Book(*row) if row else None


class MemberService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def register(self, member: Member) -> None:
        try:
            self.db.conn.execute(
                "INSERT INTO members VALUES (?, ?, ?, ?)",
                (member.member_id, member.name, member.contact, member.email),
            )
            self.db.conn.commit()
            print(f"✓ Member '{member.name}' registered.")
        except sqlite3.IntegrityError:
            raise ValueError(f"Member ID {member.member_id} already exists.")

    def view_all(self) -> List[Member]:
        rows = self.db.conn.execute("SELECT * FROM members ORDER BY member_id").fetchall()
        return [Member(*r) for r in rows]

    def get(self, member_id: int) -> Optional[Member]:
        row = self.db.conn.execute(
            "SELECT * FROM members WHERE member_id = ?", (member_id,)
        ).fetchone()
        return Member(*row) if row else None


class IssueService:
    def __init__(self, db: Database,
                 book_svc: BookService, member_svc: MemberService) -> None:
        self.db = db
        self.books = book_svc
        self.members = member_svc

    def issue(self, book_id: int, member_id: int) -> None:
        book = self.books.get(book_id)
        if not book:
            raise ValueError(f"Book ID {book_id} not found.")
        if book.quantity <= 0:
            raise ValueError("Book is not available (quantity = 0).")
        if not self.members.get(member_id):
            raise ValueError(f"Member ID {member_id} not found.")

        today = date.today()
        due = date.fromordinal(today.toordinal() + LOAN_PERIOD_DAYS)
        self.db.conn.execute(
            """INSERT INTO issues (book_id, member_id, issue_date, due_date)
               VALUES (?, ?, ?, ?)""",
            (book_id, member_id, today.isoformat(), due.isoformat()),
        )
        self.db.conn.execute(
            "UPDATE books SET quantity = quantity - 1 WHERE book_id = ?", (book_id,)
        )
        self.db.conn.commit()
        print(f"✓ Book issued. Due date: {due.isoformat()}")

    def return_book(self, issue_id: int) -> None:
        row = self.db.conn.execute(
            "SELECT book_id, due_date, return_date FROM issues WHERE issue_id = ?",
            (issue_id,),
        ).fetchone()
        if not row:
            raise ValueError(f"Issue record {issue_id} not found.")
        book_id, due_str, return_date = row
        if return_date:
            raise ValueError("This book has already been returned.")

        today = date.today()
        due = date.fromisoformat(due_str)
        overdue_days = max(0, (today - due).days)
        fine = overdue_days * FINE_PER_DAY

        self.db.conn.execute(
            "UPDATE issues SET return_date = ?, fine = ? WHERE issue_id = ?",
            (today.isoformat(), fine, issue_id),
        )
        self.db.conn.execute(
            "UPDATE books SET quantity = quantity + 1 WHERE book_id = ?", (book_id,)
        )
        self.db.conn.commit()
        print(f"✓ Book returned. Overdue days: {overdue_days} | Fine: {fine:.2f}")

    def list_issued(self) -> List[Tuple]:
        return self.db.conn.execute(
            """SELECT i.issue_id, b.title, m.name,
                      i.issue_date, i.due_date, i.return_date, i.fine
                 FROM issues i
                 JOIN books   b ON b.book_id   = i.book_id
                 JOIN members m ON m.member_id = i.member_id
             ORDER BY i.issue_id"""
        ).fetchall()


# ---------------------------------------------------------------------------
# Input helpers
# ---------------------------------------------------------------------------
def input_int(prompt: str) -> int:
    while True:
        raw = input(prompt).strip()
        try:
            return int(raw)
        except ValueError:
            print("  Please enter a valid integer.")


def input_nonempty(prompt: str) -> str:
    while True:
        raw = input(prompt).strip()
        if raw:
            return raw
        print("  Value cannot be empty.")


# ---------------------------------------------------------------------------
# Menu-driven UI
# ---------------------------------------------------------------------------
class LibraryApp:
    def __init__(self) -> None:
        self.db = Database()
        self.books = BookService(self.db)
        self.members = MemberService(self.db)
        self.issues = IssueService(self.db, self.books, self.members)

    # --- book handlers ---
    def add_book(self) -> None:
        book = Book(
            book_id=input_int("Book ID: "),
            title=input_nonempty("Title: "),
            author=input_nonempty("Author: "),
            category=input("Category: ").strip() or "General",
            quantity=input_int("Quantity: "),
        )
        self.books.add(book)

    def view_books(self) -> None:
        items = self.books.view_all()
        if not items:
            print("(no books)")
        for b in items:
            print(b)

    def search_books(self) -> None:
        term = input_nonempty("Search by Book ID / Title / Author: ")
        results = self.books.search(term)
        if not results:
            print("No matches.")
        for b in results:
            print(b)

    def update_book(self) -> None:
        bid = input_int("Book ID to update: ")
        print("Leave blank to keep current value.")
        self.books.update(
            bid,
            title=input("New title: ").strip(),
            author=input("New author: ").strip(),
            category=input("New category: ").strip(),
            quantity=(input("New quantity: ").strip() or None),
        )

    def delete_book(self) -> None:
        self.books.delete(input_int("Book ID to delete: "))

    # --- member handlers ---
    def register_member(self) -> None:
        m = Member(
            member_id=input_int("Member ID: "),
            name=input_nonempty("Name: "),
            contact=input_nonempty("Contact number: "),
            email=input_nonempty("Email: "),
        )
        self.members.register(m)

    def view_members(self) -> None:
        items = self.members.view_all()
        if not items:
            print("(no members)")
        for m in items:
            print(m)

    # --- issue handlers ---
    def issue_book(self) -> None:
        self.issues.issue(
            book_id=input_int("Book ID: "),
            member_id=input_int("Member ID: "),
        )

    def return_book(self) -> None:
        self.issues.return_book(input_int("Issue ID: "))

    def view_issued(self) -> None:
        rows = self.issues.list_issued()
        if not rows:
            print("(no issue records)")
            return
        print(f"{'ID':<4} {'Title':<25} {'Member':<20} "
              f"{'Issued':<12} {'Due':<12} {'Returned':<12} {'Fine':>6}")
        for r in rows:
            iid, title, name, issued, due, returned, fine = r
            print(f"{iid:<4} {title[:24]:<25} {name[:19]:<20} "
                  f"{issued:<12} {due:<12} {str(returned or '-'):<12} "
                  f"{fine or 0:>6.2f}")

    # --- main loop ---
    MENU = """
============ Library Management System ============
 1. Add a new book
 2. View all books
 3. Search books
 4. Update book
 5. Delete book
 6. Register new member
 7. View all members
 8. Issue a book
 9. Return a book
10. View issued books
 0. Exit
====================================================
"""

    ACTIONS = {
        "1": "add_book",
        "2": "view_books",
        "3": "search_books",
        "4": "update_book",
        "5": "delete_book",
        "6": "register_member",
        "7": "view_members",
        "8": "issue_book",
        "9": "return_book",
        "10": "view_issued",
    }

    def run(self) -> None:
        while True:
            print(self.MENU)
            choice = input("Choose an option: ").strip()
            if choice == "0":
                print("Goodbye!")
                self.db.close()
                return
            action = self.ACTIONS.get(choice)
            if not action:
                print("Invalid choice. Try again.")
                continue
            try:
                getattr(self, action)()
            except ValueError as e:
                print(f"✗ {e}")
            except Exception as e:  # last-resort safety net
                print(f"✗ Unexpected error: {e}")


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    try:
        LibraryApp().run()
    except KeyboardInterrupt:
        print("\nInterrupted. Bye!")
