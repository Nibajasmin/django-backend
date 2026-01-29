# backend/core/signals.py
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.db import transaction
from .models import Appointment, Prescription, Billing
from django.utils import timezone
import json
from datetime import timedelta
import uuid


@receiver(post_save, sender=Appointment)
def handle_appointment_billing(sender, instance, created, **kwargs):
    """
    ONE AND ONLY ONE place to handle appointment billing
    """
    # Only create billing for new appointments with a doctor
    if created and instance.doctor:
        try:
            # Check if billing already exists
            existing_bill = Billing.objects.filter(
                appointment=instance,
                billing_type='appointment'
            ).first()

            if existing_bill:
                print(f"⚠️ Bill already exists for appointment {instance.appointment_id}")
                return

            # Get consultation fee
            fee = float(instance.doctor.consultation_fee) if instance.doctor.consultation_fee else 500.00

            # Create the bill
            billing = Billing.objects.create(
                billing_id=f"BILL-{uuid.uuid4().hex[:8].upper()}",
                patient=instance.patient,
                appointment=instance,
                doctor=instance.doctor,
                billing_type='appointment',
                amount=fee,
                tax=0.00,
                discount=0.00,
                total_amount=fee,
                description=f"Consultation with Dr. {instance.doctor.full_name}",
                status='pending',
                issue_date=instance.appointment_date if instance.appointment_date else timezone.now().date(),
                due_date=instance.appointment_date + timedelta(
                    days=30) if instance.appointment_date else timezone.now().date() + timedelta(days=30),
                items=[{
                    'name': f'Consultation with Dr. {instance.doctor.full_name}',
                    'description': f'{instance.doctor.specialization} Consultation',
                    'quantity': 1,
                    'unit_price': fee,
                    'total': fee,
                    'type': 'consultation'
                }],
                notes=f'Appointment on {instance.appointment_date} at {instance.appointment_time}'
            )

            print(f"✅ Created bill {billing.billing_id} for appointment {instance.appointment_id}")

        except Exception as e:
            print(f"❌ Error creating bill for appointment: {e}")


@receiver(post_save, sender=Prescription)
def handle_prescription_billing(sender, instance, created, **kwargs):
    """
    Handle prescription billing - CREATE or UPDATE as needed
    """
    # Skip if prescription has no amount
    if instance.total_amount <= 0:
        print(f"⚠️ Prescription {instance.prescription_id} has zero amount, skipping billing")
        return

    try:
        with transaction.atomic():
            # Check if billing already exists
            existing_bill = Billing.objects.filter(
                prescription=instance,
                billing_type='prescription'
            ).first()

            # Get billing items from prescription
            items = instance.get_billing_items()

            if existing_bill:
                # UPDATE existing bill
                print(f"🔄 Updating existing bill for prescription {instance.prescription_id}")

                # Update amount and items if changed
                if float(existing_bill.total_amount) != float(instance.total_amount):
                    existing_bill.amount = float(instance.total_amount)
                    existing_bill.total_amount = float(instance.total_amount)

                # Update description if needed
                new_description = f"Prescription #{instance.prescription_id} - {instance.diagnosis[:50] if instance.diagnosis else 'Medicines'}"
                if existing_bill.description != new_description:
                    existing_bill.description = new_description

                # Update items
                existing_bill.items = items

                # Update doctor if changed
                if instance.doctor and existing_bill.doctor != instance.doctor:
                    existing_bill.doctor = instance.doctor

                # Update due date if prescription date changed
                if instance.prescribed_date and instance.prescribed_date != existing_bill.issue_date:
                    existing_bill.issue_date = instance.prescribed_date
                    existing_bill.due_date = instance.prescribed_date + timedelta(days=30)

                # Update metadata
                existing_bill.metadata = {
                    'prescription_id': instance.prescription_id,
                    'doctor_id': instance.doctor.id if instance.doctor else None,
                    'prescribed_date': instance.prescribed_date.isoformat() if instance.prescribed_date else None,
                    'total_medicines': len(items),
                    'updated_at': timezone.now().isoformat(),
                    'update_reason': 'prescription_updated'
                }

                existing_bill.save()
                print(f"✅ Updated bill {existing_bill.billing_id} for prescription {instance.prescription_id}")

            else:
                # CREATE new bill
                billing = Billing.objects.create(
                    billing_id=f"BILL-{uuid.uuid4().hex[:8].upper()}",
                    patient=instance.patient,
                    prescription=instance,
                    doctor=instance.doctor,
                    billing_type='prescription',
                    amount=float(instance.total_amount),
                    tax=0.00,
                    discount=0.00,
                    total_amount=float(instance.total_amount),
                    description=f"Prescription #{instance.prescription_id} - {instance.diagnosis[:50] if instance.diagnosis else 'Medicines'}",
                    status='pending',
                    issue_date=instance.prescribed_date if instance.prescribed_date else timezone.now().date(),
                    due_date=(instance.prescribed_date + timedelta(
                        days=30)) if instance.prescribed_date else timezone.now().date() + timedelta(days=30),
                    items=items,
                    metadata={
                        'prescription_id': instance.prescription_id,
                        'doctor_id': instance.doctor.id if instance.doctor else None,
                        'prescribed_date': instance.prescribed_date.isoformat() if instance.prescribed_date else None,
                        'total_medicines': len(items),
                        'created_at': timezone.now().isoformat()
                    },
                    notes=f'Prescribed by Dr. {instance.doctor.full_name if instance.doctor else "Unknown"} - {instance.instructions[:100] if instance.instructions else ""}'
                )

                # Link prescription to billing
                instance.billing = billing
                instance.save(update_fields=['billing'])

                print(f"✅ Created new bill {billing.billing_id} for prescription {instance.prescription_id}")

    except Exception as e:
        print(f"❌ Error handling prescription billing for {instance.prescription_id}: {e}")
        import traceback
        traceback.print_exc()


@receiver(pre_save, sender=Prescription)
def check_prescription_changes(sender, instance, **kwargs):
    """
    Check if prescription medicines/amount changed before saving
    """
    if instance.id:
        try:
            old_prescription = Prescription.objects.get(id=instance.id)

            # Compare medicines
            old_medicines = json.dumps(old_prescription.medicines,
                                       sort_keys=True) if old_prescription.medicines else "[]"
            new_medicines = json.dumps(instance.medicines, sort_keys=True) if instance.medicines else "[]"

            # Compare total amount
            old_amount = float(old_prescription.total_amount)
            new_amount = float(instance.total_amount)

            # Flag if significant changes detected
            if old_medicines != new_medicines or abs(old_amount - new_amount) > 0.01:
                print(f"📝 Prescription {instance.prescription_id} changed:")
                print(f"  - Medicines changed: {old_medicines != new_medicines}")
                print(f"  - Amount changed: {old_amount:.2f} → {new_amount:.2f}")
                instance._prescription_changed = True
            else:
                instance._prescription_changed = False

        except Prescription.DoesNotExist:
            instance._prescription_changed = False
    else:
        instance._prescription_changed = False



# IMPORTANT: Add a pre_save check for Billing model itself
@receiver(pre_save, sender=Billing)
def prevent_duplicate_billing(sender, instance, **kwargs):
    """
    Last line of defense: Prevent duplicate bills at database level
    """
    if instance.appointment and instance.billing_type == 'appointment':
        # Check if another bill already exists for this appointment
        existing = Billing.objects.filter(
            appointment=instance.appointment,
            billing_type='appointment'
        ).exclude(id=instance.id if instance.id else None).first()

        if existing:
            raise ValueError(
                f"Duplicate bill detected! Appointment {instance.appointment.appointment_id} already has bill {existing.billing_id}")

    elif instance.prescription and instance.billing_type == 'prescription':
        # Check if another bill already exists for this prescription
        existing = Billing.objects.filter(
            prescription=instance.prescription,
            billing_type='prescription'
        ).exclude(id=instance.id if instance.id else None).first()

        if existing:
            raise ValueError(
                f"Duplicate bill detected! Prescription {instance.prescription.prescription_id} already has bill {existing.billing_id}")