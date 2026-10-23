import os
import imaplib
import email
from email.header import decode_header
from dotenv import load_dotenv

load_dotenv('rose_backend/.env')
user = os.environ.get('ROSE_SMTP_USER')
password = os.environ.get('ROSE_SMTP_PASSWORD')

def decode_mime(header_val):
    if not header_val:
        return ""
    decoded_parts = decode_header(header_val)
    res = []
    for part, enc in decoded_parts:
        if isinstance(part, bytes):
            res.append(part.decode(enc or 'utf-8', errors='ignore'))
        else:
            res.append(str(part))
    return "".join(res)

print(f"Connecting to imap.gmail.com for {user}...")
try:
    mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    mail.login(user, password)
    print("LOGIN SUCCESSFUL!")
    status, messages = mail.select("INBOX", readonly=True)
    print(f"INBOX status: {status}, Total messages: {messages[0].decode()}")

    status, search_data = mail.search(None, "ALL")
    mail_ids = search_data[0].split()
    print(f"Total mails found: {len(mail_ids)}")
    for mid in mail_ids[-3:]:
        res, msg_data = mail.fetch(mid, "(BODY.PEEK[])")
        raw_email = msg_data[0][1]
        msg = email.message_from_bytes(raw_email)
        subject = decode_mime(msg.get("Subject"))
        sender = decode_mime(msg.get("From"))
        print(f"ID {mid.decode()}: From: {sender} | Subject: {subject}")
    mail.logout()
except Exception as e:
    print(f"IMAP Error: {e}")
