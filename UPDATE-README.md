# Docs Hit update

1. Back up your project folder. Then copy `config` and `converter` from this zip over the same folders in `allmaker`.
2. With your virtual environment active, run `python manage.py migrate`. This adds the table for contact messages.
3. Run `python manage.py runserver` and open http://127.0.0.1:8000/
4. To read contact messages, run `python manage.py createsuperuser` once, then open `/admin/`.
5. To show your email on the Contact us page and get messages by email, set `CONTACT_EMAIL` at the end of `config/settings.py` and add your SMTP mailer to `MAILERS`.
