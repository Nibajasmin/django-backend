# billing_service.py
from django.utils import timezone
from .models import Billing, Appointment, Prescription, PatientProfile


class BillingService:

    @staticmethod
    def create_appointment_billing(appointment_id, auto_generate=True):
        """Create billing record for an appointment"""
        try:
            appointment = Appointment.objects.get(id=appointment_id)

            # Check if billing already exists
            existing_billing = Billing.objects.filter(
                appointment=appointment,
                billing_type='appointment'
            ).exists()

            if not existing_billing and appointment.doctor:
                consultation_fee = float(appointment.doctor.consultation_fee)

                billing = Billing.objects.create(
                    patient=appointment.patient,
                    appointment=appointment,
                    doctor=appointment.doctor,
                    billing_type='appointment',
                    amount=consultation_fee,
                    total_amount=consultation_fee,
                    description=f"Consultation with Dr. {appointment.doctor.full_name}",
                    status='pending',
                    due_date=appointment.appointment_date,
                    items=[{
                        'name': f'Consultation with Dr. {appointment.doctor.full_name}',
                        'description': f'{appointment.doctor.specialization} Consultation',
                        'quantity': 1,
                        'unit_price': consultation_fee,
                        'total': consultation_fee
                    }],
                    notes=f'Appointment on {appointment.appointment_date} at {appointment.appointment_time}'
                )
                print(f"✅ Auto-created billing for appointment {appointment.id}")
                return billing
        except Exception as e:
            print(f"❌ Error creating appointment billing: {e}")
            return None

    @staticmethod
    def create_prescription_billing(prescription_id, auto_generate=True):
        """Create billing record for a prescription"""
        try:
            prescription = Prescription.objects.get(id=prescription_id)

            if prescription.total_amount <= 0:
                return None

            # Check if billing already exists
            existing_billing = Billing.objects.filter(
                prescription=prescription,
                billing_type='prescription'
            ).exists()

            if not existing_billing:
                # Get diagnosis text for description
                if prescription.diagnosis:
                    diagnosis_text = prescription.diagnosis[:50]
                    if len(prescription.diagnosis) > 50:
                        diagnosis_text += "..."
                else:
                    diagnosis_text = "Medication"

                # Prepare items list for billing
                items = []
                if prescription.medicines:
                    for medicine in prescription.medicines:
                        items.append({
                            'name': medicine.get('medicine_name', 'Medicine'),
                            'description': f"{medicine.get('dosage', '')} - {medicine.get('frequency', '')}",
                            'quantity': medicine.get('quantity', 1),
                            'unit_price': float(medicine.get('total_price', 0)) / max(medicine.get('quantity', 1), 1),
                            'total': float(medicine.get('total_price', 0))
                        })

                # Create billing record
                billing = Billing.objects.create(
                    patient=prescription.patient,
                    prescription=prescription,
                    doctor=prescription.doctor,
                    billing_type='prescription',
                    amount=prescription.total_amount,
                    total_amount=prescription.total_amount,
                    description=f"Prescription #{prescription.prescription_id}: {diagnosis_text}",
                    status='pending',
                    due_date=(prescription.prescribed_date or timezone.now().date()) + timezone.timedelta(days=30),
                    items=items if items else [
                        {
                            'name': f'Prescription #{prescription.prescription_id}',
                            'description': 'Medicines',
                            'quantity': 1,
                            'unit_price': float(prescription.total_amount),
                            'total': float(prescription.total_amount)
                        }
                    ],
                    metadata={
                        'prescription_id': prescription.prescription_id,
                        'doctor_id': prescription.doctor.id,
                        'prescribed_date': prescription.prescribed_date.isoformat() if prescription.prescribed_date else None,
                        'total_medicines': prescription.total_medicines if hasattr(prescription,
                                                                                   'total_medicines') else 0,
                        'total_days': prescription.total_days if hasattr(prescription, 'total_days') else 0,
                    }
                )
                print(f"✅ Auto-created billing for prescription {prescription.prescription_id}")
                return billing
        except Exception as e:
            print(f"❌ Error creating prescription billing: {e}")
            return None

    @staticmethod
    def sync_patient_bills(patient_id):
        """Sync/create missing bills for a patient"""
        try:
            patient = PatientProfile.objects.get(id=patient_id)

            results = {
                'appointment_bills_created': 0,
                'prescription_bills_created': 0,
                'errors': []
            }

            # Create bills for unpaid appointments
            appointments = Appointment.objects.filter(
                patient=patient,
                status__in=['Scheduled', 'Confirmed', 'Completed']
            )

            for appointment in appointments:
                # Check if bill already exists
                existing_bill = Billing.objects.filter(
                    appointment=appointment,
                    patient=patient
                ).exists()

                if not existing_bill and appointment.doctor:
                    try:
                        Billing.objects.create(
                            patient=patient,
                            appointment=appointment,
                            billing_type='appointment',
                            amount=appointment.doctor.consultation_fee,
                            total_amount=appointment.doctor.consultation_fee,
                            description=f'Appointment with Dr. {appointment.doctor.full_name}',
                            status='pending',
                            due_date=appointment.appointment_date
                        )
                        results['appointment_bills_created'] += 1
                    except Exception as e:
                        results['errors'].append(f"Appointment {appointment.id}: {str(e)}")

            # Create bills for prescriptions with amount > 0
            prescriptions = Prescription.objects.filter(
                patient=patient,
                total_amount__gt=0
            )

            for prescription in prescriptions:
                # Check if bill already exists
                existing_bill = Billing.objects.filter(
                    prescription=prescription,
                    patient=patient
                ).exists()

                if not existing_bill:
                    try:
                        Billing.objects.create(
                            patient=patient,
                            prescription=prescription,
                            billing_type='prescription',
                            amount=prescription.total_amount,
                            total_amount=prescription.total_amount,
                            description=f'Prescription #{prescription.prescription_id}',
                            status='pending',
                            due_date=prescription.prescribed_date
                        )
                        results['prescription_bills_created'] += 1
                    except Exception as e:
                        results['errors'].append(f"Prescription {prescription.id}: {str(e)}")

            return results

        except Exception as e:
            raise e