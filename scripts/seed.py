"""Add two fictional patients. Safe to run repeatedly.

python -m scripts.seed
"""

from app.db import SessionLocal, init_db
from app.schemas import PatientCreate
from app.services import patients

SEED_PATIENTS = [
    {
        "first_name": "Jane",
        "last_name": "Doe",
        "date_of_birth": "04/12/1985",
        "sex": "Female",
        "phone_number": "415-555-0132",
        "email": "jane.doe@example.com",
        "address_line_1": "742 Maple Avenue",
        "address_line_2": "Apt 4B",
        "city": "San Francisco",
        "state": "CA",
        "zip_code": "94110",
        "insurance_provider": "Blue Shield",
        "insurance_member_id": "XEH123456789",
        "emergency_contact_name": "John Doe",
        "emergency_contact_phone": "415-555-0187",
    },
    {
        "first_name": "Miguel",
        "last_name": "Santos-Rivera",
        "date_of_birth": "11/03/1972",
        "sex": "Male",
        "phone_number": "512-555-0164",
        "address_line_1": "1809 Barton Hills Drive",
        "city": "Austin",
        "state": "TX",
        "zip_code": "78704-2215",
        "preferred_language": "Spanish",
    },
]


def main() -> None:
    init_db()
    with SessionLocal() as session:
        for raw in SEED_PATIENTS:
            data = PatientCreate.model_validate(raw)
            exists = patients.find_same_person(session, data)
            if not exists:
                patients.create_patient(session, data)
            print(f"{data.first_name} {data.last_name}: {'already there' if exists else 'added'}")
        session.commit()


if __name__ == "__main__":
    main()
