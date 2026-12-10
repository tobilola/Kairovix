import os
from datetime import datetime
from zoneinfo import ZoneInfo

EQUIPMENT_LIST = ['IncuCyte', 'Fume Hood', 'Flow Cytometer', 'Centrifuge', 'Nanodrop', 'Qubit 4', 'QuantStudio 3', 'Genesis SC', 'Biorad ChemiDoc', 'C1000 Touch']
INCUCYTE_SLOTS = [['Top Left','Top Right'],['Middle Left','Middle Right'],['Bottom Left','Bottom Right']]
SLOTS = {'IncuCyte': [s for row in INCUCYTE_SLOTS for s in row], 'Fume Hood': ['Fume Hood 1','Fume Hood 2']}
KNOWN_LABS = {'adelaogala.lab@gmail.com': 'Adelaiye-Ogala Lab'}
DOMAIN_TO_LAB = {'@buffalo.edu': 'Adelaiye-Ogala Lab'}

def infer_lab(email):
    return KNOWN_LABS.get(email, next((lab for domain, lab in DOMAIN_TO_LAB.items() if email.endswith(domain)), 'Unassigned'))

def lab_today():
    return datetime.now(ZoneInfo(os.getenv('LAB_TIMEZONE', 'America/New_York'))).date()

def parse_time(day, value):
    return datetime.strptime(f'{day} {value.strip()}', '%Y-%m-%d %I:%M %p')

def normalize_email(email):
    value = email.strip().lower()
    if len(value) > 254 or value.count('@') != 1 or any(c.isspace() for c in value) or not all(value.split('@')):
        raise ValueError('Enter a valid email address.')
    return value
