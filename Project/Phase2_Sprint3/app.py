import json
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///bookTracking.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)
SEED_FILE = Path(__file__).resolve().parent / "books_seed.json"


class Book(db.Model):
    __tablename__ = "books"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False, unique=True)
    author = db.Column(db.String(120), nullable=False)
    page_count = db.Column(db.Integer, nullable=False, default=0)
    rating = db.Column(db.Integer)
    genre = db.Column(db.String(80), nullable=False, default="")
    summary = db.Column(db.Text, nullable=False, default="")

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "author": self.author,
            "page_count": self.page_count,
            "rating": self.rating,
            "genre": self.genre,
            "summary": self.summary,
        }


def init_seed_data():
    if db.session.query(Book.id).first() is not None:
        return

    with SEED_FILE.open(encoding="utf-8") as seed_file:
        seed_books = json.load(seed_file)
    if not isinstance(seed_books, list):
        raise ValueError("books_seed.json must contain a list of books")

    seeded_titles = set()
    for seed_book in seed_books:
        title = seed_book["title"]
        if title in seeded_titles:
            continue
        seeded_titles.add(title)
        db.session.add(
            Book(
                id=seed_book["id"],
                title=title,
                author=seed_book["author"],
                page_count=seed_book.get("page_count", 0),
                rating=seed_book["rating"],
            )
        )
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise


Path(app.instance_path).mkdir(parents=True, exist_ok=True)
with app.app_context():
    existing_tables = set(inspect(db.engine).get_table_names())
    if "projects" in existing_tables and "books" not in existing_tables:
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE projects RENAME TO books"))
    db.create_all()
    book_columns = {column["name"] for column in inspect(db.engine).get_columns("books")}
    if "page_count" not in book_columns:
        with db.engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE books ADD COLUMN page_count INTEGER NOT NULL DEFAULT 0")
            )
    book_columns = {column["name"] for column in inspect(db.engine).get_columns("books")}
    if "genre" not in book_columns:
        with db.engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE books ADD COLUMN genre VARCHAR(80) NOT NULL DEFAULT ''")
            )
    book_columns = {column["name"] for column in inspect(db.engine).get_columns("books")}
    if "summary" not in book_columns:
        with db.engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE books ADD COLUMN summary TEXT NOT NULL DEFAULT ''")
            )
    init_seed_data()


@app.route("/")
def index():
    bookInfo_db = [
        book.to_dict() for book in Book.query.order_by(Book.id).all()
    ]
    return render_template("index.html", books=bookInfo_db)


@app.route("/api/books")
@app.route("/api/book")
@app.route("/api/projects")
def get_books():
    books = Book.query.order_by(Book.id).all()
    return jsonify([book.to_dict() for book in books]), 200


@app.route("/books", methods=["POST"])
def add_book():
    submitted_book = request.get_json(silent=True)
    if not isinstance(submitted_book, dict):
        return jsonify(error="A book object is required."), 400

    title = submitted_book.get("title")
    author = submitted_book.get("author")
    if (
        not isinstance(title, str)
        or not title.strip()
        or not isinstance(author, str)
        or not author.strip()
    ):
        return jsonify(error="A non-empty title and author are required."), 400

    title = title.strip()
    author = author.strip()
    if len(title) > 120 or len(author) > 120:
        return jsonify(error="Title and author must be 120 characters or fewer."), 400

    rating = submitted_book.get("rating")
    if type(rating) is not int:
        return jsonify(error="An integer rating is required."), 400
    
    if rating<0 or rating>5:
        return jsonify(error="An integer rating between 0 and 5 is required."), 400

    page_count = submitted_book.get("page_count")
    if type(page_count) is not int or page_count < 0:
        return jsonify(error="A non-negative integer page count is required."), 400

    book = Book(title=title, author=author, page_count=page_count, rating=rating)
    db.session.add(book)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify(error="Unable to save the book."), 400

    return jsonify(book.to_dict()), 201


@app.route("/api/books/summary", methods=["POST"])
def generate_book_summary():
    from ai_service import (
        AIRefusalError,
        AIServiceUnavailableError,
        generate_summary,
    )

    data = request.get_json(silent=True)
    content = data.get("content") if isinstance(data, dict) else None
    if not isinstance(content, str) or not content.strip():
        return jsonify(error="A non-empty content value is required."), 400

    content = content.strip()
    try:
        details = generate_summary(content)
    except AIRefusalError:
        return jsonify(error="The AI provider refused the request."), 422
    except AIServiceUnavailableError:
        return jsonify(error="The AI provider is unavailable."), 503

    genre = details.genre.strip()
    summary = details.summary.strip()
    if not genre or not summary:
        return jsonify(error="The AI response was incomplete."), 422

    title = content.replace("\n", " ").strip()[:120]
    if not title:
        title = "Generated Book"

    base_title = title
    suffix = 2
    while db.session.query(Book.id).filter_by(title=title).first() is not None:
        suffix_text = f" {suffix}"
        title = (base_title[: 120 - len(suffix_text)] + suffix_text)
        suffix += 1

    book = Book(
        title=title,
        author="AI Generated",
        page_count=0,
        rating=0,
        genre=genre,
        summary=summary,
    )
    db.session.add(book)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify(error="Unable to save the generated book."), 400

    return jsonify(book.to_dict()), 201

    @app.errorhandler(404)
    def not_found(error):
        return jsonify(error = "not found"), 404

    @app.errorhandler(500)
    def internal(error):
        return jsonify(error = "internal error to the server"), 500


if __name__ == "__main__":
    app.run(debug=True)
