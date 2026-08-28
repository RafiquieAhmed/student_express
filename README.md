# Student Express

Flask marketplace app with:

- user registration and login
- buyer and seller roles
- seller product management
- shopping cart and checkout
- SQLite persistence

## Run locally

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`.

## Sample accounts

- Seller: `seller@example.com` / `Password123!`
- Buyer: `buyer@example.com` / `Password123!`

## Notes

- Database file: `student_express.db`
- New users can register as either buyer or seller.
