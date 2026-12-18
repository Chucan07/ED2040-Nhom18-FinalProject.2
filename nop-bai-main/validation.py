import re


EMAIL_PATTERN = re.compile(r"^[^@\s]{1,120}@[^@\s]{1,190}\.[^@\s]{2,}$")
