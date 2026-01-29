

# backend/core/models.py
from django.db import models
from django.contrib.auth.models import User, Group
from django.db.models.signals import post_save
from django.dispatch import receiver
import uuid
from datetime import date, timedelta
from django.utils import timezone
import datetime
import re
import json
# At the top of models.py, ensure you have:
from decimal import Decimal
from django.db import models

# Helper functions for defaults
def get_default_time():
    return timezone.now()

def get_default_date():
    return timezone.now().date()


def generate_medicine_id():
    """Generate unique medicine ID"""
    return f"MED-{uuid.uuid4().hex[:8].upper()}"


# ==================== DEPARTMENT MODEL ====================

class Department(models.Model):
    # Use the same choices as doctor specialization
    DEPARTMENT_CHOICES = [
        # Medical Departments
        ('General Practice', 'General Practice'),
        ('General Practitioner', 'General Practitioner'),
        ('Family Medicine', 'Family Medicine'),
        ('Internal Medicine', 'Internal Medicine'),

        # Surgical Departments
        ('General Surgery', 'General Surgery'),
        ('Surgery', 'Surgery'),
        ('Cardiothoracic Surgery', 'Cardiothoracic Surgery'),
        ('Neurosurgery', 'Neurosurgery'),
        ('Orthopedic Surgery', 'Orthopedic Surgery'),
        ('Plastic Surgery', 'Plastic Surgery'),

        # Medical Specialties
        ('Cardiology', 'Cardiology'),
        ('Dermatology', 'Dermatology'),
        ('Pediatrics', 'Pediatrics'),
        ('Orthopedics', 'Orthopedics'),
        ('Neurology', 'Neurology'),

        # Women's Health
        ('Gynecology', 'Gynecology'),
        ('Gynecology & Obstetrics', 'Gynecology & Obstetrics'),
        ('Obstetrics', 'Obstetrics'),

        ('ENT', 'ENT'),
        ('Psychiatry', 'Psychiatry'),
        ('Urology', 'Urology'),
        ('Ophthalmology', 'Ophthalmology'),
        ('General Medicine', 'General Medicine'),
        ('Pulmonology', 'Pulmonology'),
        ('Gastroenterology', 'Gastroenterology'),
        ('Endocrinology', 'Endocrinology'),
        ('Nephrology', 'Nephrology'),
        ('Rheumatology', 'Rheumatology'),
        ('Oncology', 'Oncology'),
        ('Hematology', 'Hematology'),
        ('Infectious Diseases', 'Infectious Diseases'),
        ('Emergency Medicine', 'Emergency Medicine'),

        # Rehabilitation
        ('Physical Therapy', 'Physical Therapy'),
        ('Physiotherapy', 'Physiotherapy'),

        # Alternative Medicine
        ('Dentistry', 'Dentistry'),
        ('Ayurveda', 'Ayurveda'),
        ('Homeopathy', 'Homeopathy'),

        # Diagnostic Departments
        ('Pathology', 'Pathology'),
        ('Laboratory', 'Laboratory'),
        ('Radiology', 'Radiology'),
        ('Anesthesiology', 'Anesthesiology'),

        # Hospital Services
        ('ICU', 'ICU'),
        ('Emergency Department', 'Emergency Department'),
        ('Outpatient Department', 'Outpatient Department'),
        ('Inpatient Department', 'Inpatient Department'),
        ('Operation Theater', 'Operation Theater'),

        # Support Departments
        ('Pharmacy', 'Pharmacy'),
        ('Dietary Department', 'Dietary Department'),
        ('Medical Records', 'Medical Records'),

        # Administrative Departments
        ('Administration', 'Administration'),
        ('Housekeeping', 'Housekeeping'),
        ('Security', 'Security'),
        ('Maintenance', 'Maintenance'),
        ('IT Department', 'IT Department'),
        ('Human Resources', 'Human Resources'),
        ('Finance', 'Finance'),

        ('Other', 'Other'),
    ]

    name = models.CharField(max_length=200, choices=DEPARTMENT_CHOICES)
    # ... rest of the model ...

    description = models.TextField(blank=True)
    head_of_department = models.ForeignKey(
        'DoctorProfile',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='headed_departments',
        help_text="Head of this department"
    )

    # Contact Information
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    location = models.CharField(max_length=200, blank=True)
    floor = models.CharField(max_length=50, blank=True)
    room_number = models.CharField(max_length=50, blank=True)

    # Department Statistics
    total_doctors = models.IntegerField(default=0, editable=False)
    total_staff = models.IntegerField(default=0, editable=False)
    total_beds = models.IntegerField(default=0)
    available_beds = models.IntegerField(default=0, editable=False)

    # Department Status
    is_active = models.BooleanField(default=True)
    opening_hours = models.CharField(max_length=100, default='9:00 AM - 5:00 PM')

    # System fields
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Department'
        verbose_name_plural = 'Departments'

    def __str__(self):
        return self.get_name_display() if self.name in dict(self.DEPARTMENT_CHOICES) else self.name

    def save(self, *args, **kwargs):
        # Auto-populate name display if it's a choice
        super().save(*args, **kwargs)


    def get_doctors(self):
        """Get all doctors in this department"""
        # Use the related_name='doctors' from DoctorProfile
        return self.doctors.all()

    def get_doctors_by_specialization(self):
        """Get doctors whose specialization matches department name"""
        return DoctorProfile.objects.filter(specialization=self.name)

    @property
    def all_doctors(self):
        """Get both directly linked doctors and doctors by specialization"""
        linked_doctors = list(self.get_doctors())
        specialization_doctors = list(self.get_doctors_by_specialization())

        # Combine and remove duplicates
        all_doctors = linked_doctors + specialization_doctors
        unique_doctors = []
        seen_ids = set()

        for doctor in all_doctors:
            if doctor.id not in seen_ids:
                seen_ids.add(doctor.id)
                unique_doctors.append(doctor)

        return unique_doctors

    @property
    def doctor_count_display(self):
        """Display count of doctors (linked + by specialization)"""
        return len(self.all_doctors)


    def get_active_doctors(self):
        """Get all active doctors in this department"""
        return self.get_doctors().filter(is_available=True, is_active=True)

    def update_statistics(self):
        """Update department statistics"""
        self.total_doctors = self.get_doctors().count()
        self.total_staff = Staff.objects.filter(department=self).count()
        # Update available beds based on hospital facilities
        facilities = HospitalFacility.objects.filter(
            department=self,
            status='available',
            facility_type__in=['ward', 'icu']
        )
        self.available_beds = facilities.aggregate(
            total=models.Sum('capacity') - models.Sum('current_occupancy')
        )['total'] or 0
        self.save(update_fields=['total_doctors', 'total_staff', 'available_beds'])

    def get_department_head_display(self):
        """Display the department head information"""
        if self.head_of_department:
            return f"Dr. {self.head_of_department.full_name}"
        return "Not Assigned"

    @property
    def doctor_count(self):
        return self.get_doctors().count()

    @property
    def staff_count(self):
        return Staff.objects.filter(department=self).count()

# ==================== PATIENT PROFILE ====================
class PatientProfile(models.Model):
    GENDER_CHOICES = [
        ('Male', 'Male'),
        ('Female', 'Female'),
        ('Other', 'Other'),
    ]

    BLOOD_GROUP_CHOICES = [
        ('A+', 'A+'), ('A-', 'A-'),
        ('B+', 'B+'), ('B-', 'B-'),
        ('AB+', 'AB+'), ('AB-', 'AB-'),
        ('O+', 'O+'), ('O-', 'O-'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='patient_profile')
    full_name = models.CharField(max_length=100, blank=True)
    date_of_birth = models.DateField(blank=True, null=True)
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES, default='Other')
    blood_group = models.CharField(max_length=3, choices=BLOOD_GROUP_CHOICES, blank=True, null=True)
    height = models.FloatField(blank=True, null=True, help_text='Height in cm')
    weight = models.FloatField(blank=True, null=True, help_text='Weight in kg')
    contact_number = models.CharField(max_length=15, blank=True, null=True)
    emergency_contact_name = models.CharField(max_length=100, blank=True, null=True)
    emergency_contact = models.CharField(max_length=15, blank=True, null=True)
    address = models.TextField(blank=True, null=True)

    # Medical information
    allergies = models.TextField(blank=True, default='')
    chronic_conditions = models.TextField(blank=True, default='')

    # Insurance
    insurance_provider = models.CharField(max_length=200, blank=True, null=True)
    insurance_policy_number = models.CharField(max_length=100, blank=True, null=True)

    # STRIPE INTEGRATION FIELD
    stripe_customer_id = models.CharField(max_length=255, blank=True, null=True)

    # System fields
    patient_id = models.CharField(max_length=50, unique=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.full_name or f"Patient {self.id}"

    @property
    def email(self):
        return self.user.email if self.user else ""

    @property
    def age(self):
        if self.date_of_birth:
            today = date.today()
            age = today.year - self.date_of_birth.year
            if (today.month, today.day) < (self.date_of_birth.month, self.date_of_birth.day):
                age -= 1
            return age
        return None

    def save(self, *args, **kwargs):
        if not self.patient_id:
            self.patient_id = f"PAT-{uuid.uuid4().hex[:8].upper()}"

        # Auto-populate full_name from user if not provided
        if not self.full_name and self.user:
            self.full_name = self.user.get_full_name()

        super().save(*args, **kwargs)

    @property
    def bmi(self):
        if self.height and self.weight:
            height_m = self.height / 100
            return round(self.weight / (height_m * height_m), 2)
        return None


# ==================== DOCTOR PROFILE ====================
class DoctorProfile(models.Model):
    # Add specialization choices - UPDATED TO MATCH DEPARTMENTS
    SPECIALIZATION_CHOICES = [
        # Medical Specialties
        ('General Practice', 'General Practice'),
        ('General Practitioner', 'General Practitioner'),
        ('Family Medicine', 'Family Medicine'),
        ('Internal Medicine', 'Internal Medicine'),

        # Surgical Specialties
        ('General Surgery', 'General Surgery'),
        ('Surgery', 'Surgery'),
        ('Cardiothoracic Surgery', 'Cardiothoracic Surgery'),
        ('Neurosurgery', 'Neurosurgery'),
        ('Orthopedic Surgery', 'Orthopedic Surgery'),
        ('Plastic Surgery', 'Plastic Surgery'),

        # Medical Specialties
        ('Cardiology', 'Cardiology'),
        ('Dermatology', 'Dermatology'),
        ('Pediatrics', 'Pediatrics'),
        ('Orthopedics', 'Orthopedics'),
        ('Neurology', 'Neurology'),

        # Women's Health - UPDATED TO MATCH DEPARTMENT
        ('Gynecology & Obstetrics', 'Gynecology & Obstetrics'),
        ('Gynecology', 'Gynecology'),
        ('Obstetrics', 'Obstetrics'),

        ('ENT', 'ENT'),
        ('ENT Surgery', 'ENT Surgery'),
        ('Psychiatry', 'Psychiatry'),
        ('Urology', 'Urology'),
        ('Ophthalmology', 'Ophthalmology'),
        ('Ophthalmology Surgery', 'Ophthalmology Surgery'),
        ('General Medicine', 'General Medicine'),
        ('Pulmonology', 'Pulmonology'),
        ('Gastroenterology', 'Gastroenterology'),
        ('Endocrinology', 'Endocrinology'),
        ('Nephrology', 'Nephrology'),
        ('Rheumatology', 'Rheumatology'),
        ('Oncology', 'Oncology'),
        ('Hematology', 'Hematology'),
        ('Infectious Diseases', 'Infectious Diseases'),
        ('Emergency Medicine', 'Emergency Medicine'),

        # Rehabilitation
        ('Physical Therapy', 'Physical Therapy'),
        ('Physiotherapy', 'Physiotherapy'),

        # Alternative Medicine
        ('Dentistry', 'Dentistry'),
        ('Ayurveda', 'Ayurveda'),
        ('Homeopathy', 'Homeopathy'),

        # Diagnostic Specialties
        ('Pathology', 'Pathology'),
        ('Radiology', 'Radiology'),
        ('Anesthesiology', 'Anesthesiology'),

        ('Other', 'Other'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='doctor_profile')
    specialization = models.CharField(max_length=200, choices=SPECIALIZATION_CHOICES, default='General Practitioner')

    # KEEP ONLY THIS ONE - remove the duplicate below
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='doctors',
        help_text="Primary department"  # Add help_text here
    )

    qualification = models.CharField(max_length=200, blank=True, null=True)
    years_of_experience = models.IntegerField(default=0)
    consultation_fee = models.DecimalField(max_digits=10, decimal_places=2, default=500.00)
    license_number = models.CharField(max_length=100, blank=True, null=True)
    hospital = models.CharField(max_length=200, blank=True, null=True)
    phone = models.CharField(max_length=20, blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    bio = models.TextField(blank=True, null=True)
    rating = models.DecimalField(max_digits=3, decimal_places=2, default=0.0)
    is_available = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # REMOVE THIS DUPLICATE DEPARTMENT FIELD (lines 83-90 in your code)
    # department = models.ForeignKey(
    #     Department,
    #     on_delete=models.SET_NULL,
    #     null=True,
    #     blank=True,
    #     related_name='doctors',
    #     help_text="Primary department"
    # )

    # Keep secondary_departments
    secondary_departments = models.ManyToManyField(
        Department,
        blank=True,
        related_name='secondary_doctors',
        help_text="Additional departments this doctor works in"
    )

    working_days = models.CharField(max_length=255, default='Monday-Friday')
    working_hours = models.CharField(max_length=255, default='9:00 AM - 5:00 PM')

    class Meta:
        verbose_name = 'Doctor Profile'
        verbose_name_plural = 'Doctor Profiles'

    def __str__(self):
        return f"Dr. {self.user.get_full_name() or self.user.username}"

    @property
    def full_name(self):
        """Get doctor's full name"""
        if self.user:
            name = self.user.get_full_name()
            if name:
                return name
        return f"Dr. {self.user.username if self.user else 'Unknown'}"

    @property
    def experience(self):
        """Get formatted experience string"""
        if self.years_of_experience > 0:
            return f"{self.years_of_experience} years"
        return "Fresh"

    def get_all_departments(self):
        """Get all departments this doctor is associated with"""
        departments = []
        if self.department:
            departments.append(self.department)
        departments.extend(list(self.secondary_departments.all()))
        return list(set(departments))

    def get_department_display(self):
        """Get formatted department display"""
        if self.department:
            return self.department.get_name_display()
        return "Not Assigned"

    def save(self, *args, **kwargs):
        """
        Override save to auto-assign department based on specialization
        """
        # Call super().save() first to ensure we have an ID
        super().save(*args, **kwargs)

        # Now auto-assign department if needed
        if not self.department and self.specialization:
            self.auto_assign_department()
            # Save again with department
            super().save(update_fields=['department'])

    def auto_assign_department(self):
        """
        Auto-assign department based on specialization
        """
        try:
            if not self.specialization:
                return None

            # Try exact match
            department = Department.objects.filter(name=self.specialization).first()

            if not department:
                # Try case-insensitive match
                department = Department.objects.filter(name__iexact=self.specialization).first()

            if not department:
                # Try to find similar department
                from django.db.models import Q

                # Remove 'Surgery' suffix for matching
                search_name = self.specialization
                if ' Surgery' in search_name:
                    search_name = search_name.replace(' Surgery', '')

                department = Department.objects.filter(
                    Q(name__icontains=search_name) |
                    Q(name__icontains=self.specialization.split()[
                        0] if ' ' in self.specialization else self.specialization)
                ).first()

            if department:
                self.department = department
                print(f"✅ Auto-assigned Dr. {self.full_name} to {department.name}")
                return department
            else:
                print(f"⚠️ No department found for specialization: {self.specialization}")

                # Optionally create the department if it doesn't exist
                # department = Department.objects.create(
                #     name=self.specialization,
                #     description=f"{self.specialization} Department"
                # )
                # self.department = department
                # return department

                return None

        except Exception as e:
            print(f"❌ Error auto-assigning department: {e}")
            return None

# ==================== APPOINTMENT MODEL ====================

class Appointment(models.Model):
    STATUS_CHOICES = [
        ('Scheduled', 'Scheduled'),
        ('Confirmed', 'Confirmed'),
        ('Completed', 'Completed'),
        ('Cancelled', 'Cancelled'),
    ]

    patient = models.ForeignKey(PatientProfile, on_delete=models.CASCADE, related_name='appointments')
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='appointments')

    appointment_date = models.DateField(default=get_default_date)
    appointment_time = models.TimeField(default='09:00:00')

    reason = models.TextField(default='Regular Checkup')
    symptoms = models.TextField(blank=True, default='')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Scheduled')

    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    appointment_id = models.CharField(max_length=20, unique=True, blank=True)
    duration = models.PositiveIntegerField(default=30, help_text='Duration in minutes')
    updated_at = models.DateTimeField(auto_now=True)

    billing_status = models.CharField(
        max_length=20,
        choices=[
            ('pending', 'Pending'),
            ('paid', 'Paid'),
            ('cancelled', 'Cancelled'),
        ],
        default='pending'
    )
    # Cancellation fields
    cancelled_by = models.CharField(max_length=50, blank=True, null=True)
    cancelled_at = models.DateTimeField(blank=True, null=True)

    payment_status = models.CharField(
        max_length=20,
        choices=[
            ('pending', 'Pending'),
            ('paid', 'Paid'),
            ('cancelled', 'Cancelled'),
        ],
        default='pending'
    )

    class Meta:
        ordering = ['-appointment_date', '-appointment_time']

    def __str__(self):
        return f"Appointment: {self.patient.full_name} with {self.doctor.full_name} on {self.appointment_date}"

    def save(self, *args, **kwargs):
        # REMOVED ALL BILLING CHECK LOGIC
        # Signals will handle billing creation and status updates

        # Generate appointment_id only if it doesn't exist
        if not self.appointment_id:
            self.appointment_id = f"APT-{uuid.uuid4().hex[:8].upper()}"

        # Only save basic fields
        super().save(*args, **kwargs)

    # REMOVE this method completely (if it exists)
    # def create_billing_record(self):
    #     """Signals will handle this"""
    #     pass

# ==================== OTHER MODELS ====================
class MedicalRecord(models.Model):
    patient = models.ForeignKey(PatientProfile, on_delete=models.CASCADE, related_name='medical_records')
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='medical_records')
    title = models.CharField(max_length=200)
    description = models.TextField()
    date = models.DateField(default=get_default_date)
    findings = models.TextField(blank=True)
    recommendations = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title} - {self.patient.full_name}"



# ==================== PRESCRIPTION MODEL ====================

class Prescription(models.Model):
    """Enhanced Prescription model with detailed medicine information"""
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('active', 'Active'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
        ('sent_to_pharmacy', 'Sent to Pharmacy'),
        ('ready_for_pickup', 'Ready for Pickup'),
        ('dispensed', 'Dispensed'),
        ('processing', 'Processing'),
    ]

    prescription_id = models.CharField(max_length=50, unique=True, blank=True)
    patient = models.ForeignKey(PatientProfile, on_delete=models.CASCADE, related_name='prescriptions')
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='prescriptions')

    # Medical details
    diagnosis = models.TextField(blank=True, null=True)
    instructions = models.TextField(blank=True, null=True)
    notes = models.TextField(blank=True, null=True)

    # Medicine details - JSONField stores Python objects directly
    medicines = models.JSONField(default=list)

    # ====== TOTAL CALCULATION FIELDS ======
    total_quantity = models.PositiveIntegerField(default=0)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    total_medicines = models.PositiveIntegerField(default=0)
    total_days = models.PositiveIntegerField(default=0)
    total_dosage_units = models.PositiveIntegerField(default=0)

    billing = models.ForeignKey(
        'Billing',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='linked_prescription'
    )

    # Status and dates
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='draft')
    prescribed_date = models.DateField(default=get_default_date)
    valid_until = models.DateField(blank=True, null=True)
    next_followup = models.DateField(blank=True, null=True)

    # Pharmacy integration
    pharmacy = models.ForeignKey('Pharmacy', on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='prescriptions')
    sent_to_pharmacy_at = models.DateTimeField(blank=True, null=True)
    pharmacy_notes = models.TextField(blank=True, null=True)
    dispensed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='dispensed_prescriptions')
    dispensed_at = models.DateTimeField(blank=True, null=True)

    # System fields
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    payment_status = models.CharField(
        max_length=20,
        choices=[
            ('pending', 'Pending'),
            ('paid', 'Paid'),
            ('cancelled', 'Cancelled'),
        ],
        default='pending'
    )

    def __str__(self):
        return f"Prescription {self.prescription_id} - {self.patient.full_name}"

    def save(self, *args, **kwargs):
        # Generate unique prescription_id if not set
        if not self.prescription_id:
            self.prescription_id = f"RX-{uuid.uuid4().hex[:12].upper()}"

        # Calculate totals before saving
        self.calculate_totals()

        # Set prescribed date if not set
        if not self.prescribed_date:
            self.prescribed_date = timezone.now().date()

        # Set valid_until if not set (default 30 days)
        if not self.valid_until and self.prescribed_date:
            self.valid_until = self.prescribed_date + timedelta(days=30)

        # Save the prescription - NO BILLING CREATION HERE
        super().save(*args, **kwargs)

    def calculate_totals(self):
        """Calculate total amounts from medicines"""
        if self.medicines:
            # Handle different formats of medicines
            medicines_list = []

            if isinstance(self.medicines, str):
                try:
                    medicines_list = json.loads(self.medicines)
                except:
                    medicines_list = []
            elif isinstance(self.medicines, list):
                medicines_list = self.medicines

            total_amount = 0
            total_quantity = 0
            total_medicines = len(medicines_list)

            for medicine in medicines_list:
                if isinstance(medicine, dict):
                    quantity = int(medicine.get('quantity', 1))
                    unit_price = float(medicine.get('unit_price', 0))
                    total_price = quantity * unit_price

                    # Update medicine dict with calculated price
                    medicine['total_price'] = total_price
                    total_amount += total_price
                    total_quantity += quantity

            self.total_amount = total_amount
            self.total_quantity = total_quantity
            self.total_medicines = total_medicines

            # Update medicines with calculated prices
            self.medicines = medicines_list
        else:
            # Reset totals if no medicines
            self.total_amount = 0
            self.total_quantity = 0
            self.total_medicines = 0

    @property
    def is_active(self):
        return self.status in ['draft', 'active', 'sent_to_pharmacy', 'ready_for_pickup', 'processing']

    # REMOVE this method completely (signals will handle billing)
    # def create_billing_record(self):
    #     """Signals will handle billing creation"""
    #     pass

    def get_billing_items(self):
        """Convert medicines to billing items format"""
        items = []

        if self.medicines:
            medicines_list = self.medicines if isinstance(self.medicines, list) else []

            for med in medicines_list:
                if isinstance(med, dict):
                    item = {
                        'name': med.get('medicine_name', med.get('name', 'Unknown Medicine')),
                        'description': f"{med.get('dosage', '')} - {med.get('frequency', '')}",
                        'quantity': int(med.get('quantity', 1)),
                        'unit_price': float(med.get('unit_price', 0)),
                        'total': float(med.get('total_price', 0)),
                        'type': 'medicine',
                        'medicine_id': med.get('medicine_id', ''),
                        'generic_name': med.get('generic_name', ''),
                        'strength': med.get('strength', ''),
                        'duration': med.get('duration', '')
                    }
                    items.append(item)

        # If no items but has amount, create a summary item
        if not items and self.total_amount > 0:
            items.append({
                'name': f'Prescription #{self.prescription_id}',
                'description': self.diagnosis[:100] if self.diagnosis else 'Medicines',
                'quantity': 1,
                'unit_price': float(self.total_amount),
                'total': float(self.total_amount),
                'type': 'prescription_summary'
            })

        return items

    def update_billing(self):
        """Manually update associated billing"""
        try:
            from core.signals import handle_prescription_billing
            handle_prescription_billing(sender=Prescription, instance=self, created=False)
            return True
        except Exception as e:
            print(f"Error updating billing: {e}")
            return False


# ==================== BILLING MODEL ====================
class Billing(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('partially_paid', 'Partially Paid'),
        ('paid', 'Paid'),
        ('cancelled', 'Cancelled'),
        ('overdue', 'Overdue'),
    ]

    TYPE_CHOICES = [
        ('appointment', 'Appointment'),
        ('prescription', 'Prescription'),
        ('other', 'Other'),
    ]

    PAYMENT_METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('credit_card', 'Credit Card'),
        ('debit_card', 'Debit Card'),
        ('insurance', 'Insurance'),
        ('stripe', 'Online Payment (Stripe)'),
    ]

    # Payment Status Choices for Stripe
    PAYMENT_STATUS_CHOICES = [
        ('requires_payment_method', 'Requires Payment Method'),
        ('requires_confirmation', 'Requires Confirmation'),
        ('requires_action', 'Requires Action'),
        ('processing', 'Processing'),
        ('requires_capture', 'Requires Capture'),
        ('canceled', 'Canceled'),
        ('succeeded', 'Succeeded'),
    ]

    billing_id = models.CharField(max_length=20, unique=True, blank=True)
    patient = models.ForeignKey(PatientProfile, on_delete=models.CASCADE, related_name='bills')

    # Link to appointment or prescription (both optional, one or the other)
    appointment = models.ForeignKey(
        'Appointment',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bills'
    )
    prescription = models.ForeignKey(
        'Prescription',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='prescription_bills'
    )

    # Ensure doctor field can come from either appointment or prescription
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bills'
    )

    # Billing type
    billing_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='appointment')

    # Amount details
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    tax = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')

    # Payment details
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, blank=True, null=True)
    paid_date = models.DateField(blank=True, null=True)

    # ====== STRIPE INTEGRATION FIELDS ======
    stripe_payment_intent_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_customer_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_payment_method_id = models.CharField(max_length=255, blank=True, null=True)
    stripe_payment_status = models.CharField(
        max_length=30,
        choices=PAYMENT_STATUS_CHOICES,
        blank=True,
        null=True
    )
    stripe_receipt_url = models.URLField(blank=True, null=True)
    stripe_invoice_url = models.URLField(blank=True, null=True)
    # =======================================

    # Dates
    issue_date = models.DateField(default=get_default_date)
    due_date = models.DateField(default=get_default_date)

    # Description
    description = models.TextField(blank=True)

    # Items
    items = models.JSONField(default=list, blank=True)

    # Metadata field
    metadata = models.JSONField(default=dict, blank=True)

    # Notes
    notes = models.TextField(blank=True, default='')

    # System fields
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        # ADD THESE UNIQUE CONSTRAINTS
        constraints = [
            models.UniqueConstraint(
                fields=['appointment', 'billing_type'],
                name='unique_appointment_billing',
                condition=models.Q(billing_type='appointment')
            ),
            models.UniqueConstraint(
                fields=['prescription', 'billing_type'],
                name='unique_prescription_billing',
                condition=models.Q(billing_type='prescription')
            ),
        ]


    def __str__(self):
        return f"Bill {self.billing_id} - {self.patient.full_name} - ₹{self.total_amount}"



    def save(self, *args, **kwargs):
        # Generate billing_id if not set
        if not self.billing_id:
            self.billing_id = f"BILL-{uuid.uuid4().hex[:8].upper()}"

        # Auto-populate doctor if not set
        if not self.doctor:
            if self.appointment and self.appointment.doctor:
                self.doctor = self.appointment.doctor
            elif self.prescription and self.prescription.doctor:
                self.doctor = self.prescription.doctor

        # Auto-set billing type
        if not self.billing_type:
            if self.appointment:
                self.billing_type = 'appointment'
            elif self.prescription:
                self.billing_type = 'prescription'
            else:
                self.billing_type = 'other'

        # REMOVED AUTO-CALCULATION LOGIC
        # The models/signals should set this correctly

        # Auto-set description if not set
        if not self.description:
            if self.appointment:
                self.description = f"Consultation with Dr. {self.appointment.doctor.full_name}"
            elif self.prescription:
                self.description = f"Medicines from prescription #{self.prescription.prescription_id}"
            else:
                self.description = f"Medical Services Bill"

        # Update status based on stripe payment status
        if self.stripe_payment_status == 'succeeded':
            self.status = 'paid'
            if not self.paid_date:
                self.paid_date = timezone.now().date()
            if not self.payment_method:
                self.payment_method = 'stripe'

        super().save(*args, **kwargs)



    @property
    def is_paid(self):
        return self.status == 'paid'

    class Meta:
        ordering = ['-created_at']

    @property
    def stripe_payment_info(self):
        """Property to return Stripe payment information"""
        return {
            'payment_intent_id': self.stripe_payment_intent_id,
            'payment_status': self.stripe_payment_status,
            'receipt_url': self.stripe_receipt_url,
            'invoice_url': self.stripe_invoice_url,
            'last_updated': self.updated_at.isoformat() if self.updated_at else None,
        }



    @property
    def related_entity(self):
        if self.appointment:
            return {
                'type': 'appointment',
                'id': self.appointment.id,
                'appointment_id': self.appointment.appointment_id,
                'date': self.appointment.appointment_date
            }
        elif self.prescription:
            return {
                'type': 'prescription',
                'id': self.prescription.id,
                'prescription_id': self.prescription.prescription_id,
                'date': self.prescription.prescribed_date
            }
        return None

# ==================== HEALTH EDUCATION ====================

class HealthEducation(models.Model):
    title = models.CharField(max_length=200)
    content = models.TextField()
    is_published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


# # ==================== SLOT MODEL ====================
# class Slot(models.Model):
#     DAY_CHOICES = [
#         ('monday', 'Monday'),
#         ('tuesday', 'Tuesday'),
#         ('wednesday', 'Wednesday'),
#         ('thursday', 'Thursday'),
#         ('friday', 'Friday'),
#         ('saturday', 'Saturday'),
#         ('sunday', 'Sunday'),
#     ]
#
#     STATUS_CHOICES = [
#         ('available', 'Available'),
#         ('booked', 'Booked'),
#         ('reserved', 'Reserved'),
#         ('cancelled', 'Cancelled'),
#         ('completed', 'Completed'),
#     ]
#
#     SLOT_TYPE_CHOICES = [
#         ('consultation', 'Consultation'),
#         ('follow_up', 'Follow-up'),
#         ('emergency', 'Emergency'),
#         ('checkup', 'Regular Checkup'),
#     ]
#
#     # Basic Information
#     doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='slots')
#     date = models.DateField(default=get_default_date)
#     start_time = models.TimeField(default='09:00:00')
#     end_time = models.TimeField(default='17:00:00')
#     day_of_week = models.CharField(max_length=10, choices=DAY_CHOICES)
#
#     # Slot Details
#     slot_type = models.CharField(max_length=20, choices=SLOT_TYPE_CHOICES, default='consultation')
#     status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='available')
#
#     # Appointment Information
#     patient = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='booked_slots')
#
#     # Duration and Buffer
#     duration_minutes = models.PositiveIntegerField(default=30)
#
#     # Recurrence
#     is_recurring = models.BooleanField(default=False)
#     recurring_end_date = models.DateField(null=True, blank=True)
#     recurring_pattern = models.CharField(max_length=20, choices=[
#         ('daily', 'Daily'),
#         ('weekly', 'Weekly'),
#         ('biweekly', 'Bi-weekly'),
#         ('monthly', 'Monthly'),
#     ], null=True, blank=True)
#
#     # Constraints
#     max_patients = models.PositiveIntegerField(default=1)
#     current_patients = models.PositiveIntegerField(default=0)
#
#     # Notes and Restrictions
#     notes = models.TextField(blank=True, null=True)
#     is_online = models.BooleanField(default=True)
#     is_offline = models.BooleanField(default=True)
#
#     # Metadata
#     created_at = models.DateTimeField(auto_now_add=True)
#     updated_at = models.DateTimeField(auto_now=True)
#
#     class Meta:
#         ordering = ['date', 'start_time']
#         unique_together = ['doctor', 'date', 'start_time']
#
#     def __str__(self):
#         return f"{self.doctor.full_name} - {self.date} {self.start_time.strftime('%I:%M %p')} ({self.status})"
#
#
# # ==================== AVAILABILITY SCHEDULE ====================
# class DoctorAvailability(models.Model):
#     """Weekly availability schedule for doctors"""
#     DAY_CHOICES = [
#         (0, 'Monday'),
#         (1, 'Tuesday'),
#         (2, 'Wednesday'),
#         (3, 'Thursday'),
#         (4, 'Friday'),
#         (5, 'Saturday'),
#         (6, 'Sunday'),
#     ]
#
#     doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name='availability')
#     day_of_week = models.IntegerField(choices=DAY_CHOICES)
#     start_time = models.TimeField(default='09:00:00')
#     end_time = models.TimeField(default='17:00:00')
#     is_available = models.BooleanField(default=True)
#     max_appointments = models.PositiveIntegerField(default=10)
#
#     class Meta:
#         unique_together = ['doctor', 'day_of_week']
#         ordering = ['day_of_week', 'start_time']
#
#     def __str__(self):
#         return f"{self.doctor.full_name} - {self.get_day_of_week_display()} {self.start_time}-{self.end_time}"





# IMPORTANT: Define Pharmacy first or use string reference
class Pharmacy(models.Model):
    """Pharmacy model"""
    name = models.CharField(max_length=200)
    location = models.TextField()
    phone = models.CharField(max_length=15, blank=True, null=True)
    email = models.EmailField(blank=True, null=True)
    in_charge = models.CharField(max_length=100, blank=True, null=True)
    contact_person = models.CharField(max_length=100, blank=True, null=True)
    opening_hours = models.TextField(blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name_plural = 'Pharmacies'
        ordering = ['name']


class PharmacistProfile(models.Model):
    """Pharmacist profile model"""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='pharmacist_profile')
    full_name = models.CharField(max_length=100, blank=True)
    license_number = models.CharField(max_length=100, unique=True, blank=True, null=True)
    # Use string reference if Pharmacy is defined below
    pharmacy = models.ForeignKey('Pharmacy', on_delete=models.SET_NULL, related_name='pharmacists', null=True, blank=True)
    experience = models.PositiveIntegerField(default=0)
    specialization = models.CharField(max_length=100, blank=True, null=True)
    is_available = models.BooleanField(default=True)
    contact_number = models.CharField(max_length=15, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Pharmacist: {self.full_name or self.user.username}"

    def save(self, *args, **kwargs):
        # Check if license number is empty
        if not self.license_number or self.license_number == '':
            # Generate a unique license number
            while True:
                new_license = f"PHARM-{uuid.uuid4().hex[:8].upper()}"
                # Check if this license number already exists
                if not PharmacistProfile.objects.filter(license_number=new_license).exists():
                    self.license_number = new_license
                    break

        if not self.full_name and self.user:
            self.full_name = self.user.get_full_name()

        super().save(*args, **kwargs)

    class Meta:
        ordering = ['-created_at']

# ==================== MEDICINE MODEL ====================
class Medicine(models.Model):
    CATEGORY_CHOICES = [
        ('tablet', 'Tablet'),
        ('capsule', 'Capsule'),
        ('syrup', 'Syrup'),
        ('injection', 'Injection'),
        ('ointment', 'Ointment'),
        ('drops', 'Drops'),
        ('inhaler', 'Inhaler'),
        ('other', 'Other'),
    ]

    SPECIALIZATION_CHOICES = [
        ('general', 'General'),
        ('cardiology', 'Cardiology'),
        ('neurology', 'Neurology'),
        ('orthopedics', 'Orthopedics'),
        ('pediatrics', 'Pediatrics'),
        ('gynecology', 'Gynecology'),
        ('dermatology', 'Dermatology'),
        ('psychiatry', 'Psychiatry'),
        ('gastroenterology', 'Gastroenterology'),
        ('pulmonology', 'Pulmonology'),
        ('endocrinology', 'Endocrinology'),
        ('ophthalmology', 'Ophthalmology'),
        ('ent', 'ENT'),
        ('urology', 'Urology'),
        ('oncology', 'Oncology'),
    ]

    medicine_id = models.CharField(max_length=20, unique=True, default=generate_medicine_id)
    name = models.CharField(max_length=200)
    generic_name = models.CharField(max_length=200, blank=True, null=True)
    brand = models.CharField(max_length=100, blank=True, null=True)
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default='tablet')
    specialization = models.CharField(max_length=50, choices=SPECIALIZATION_CHOICES, default='general')
    strength = models.CharField(max_length=100, blank=True, null=True)
    form = models.CharField(max_length=100, blank=True, null=True)
    quantity = models.IntegerField(default=0)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    reorder_level = models.IntegerField(default=10)
    expiry_date = models.DateField(null=True, blank=True)
    batch_number = models.CharField(max_length=100, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    side_effects = models.TextField(blank=True, null=True)
    precautions = models.TextField(blank=True, null=True)
    requires_prescription = models.BooleanField(default=True)
    is_available = models.BooleanField(default=True)
    pharmacy = models.ForeignKey('Pharmacy', on_delete=models.CASCADE, related_name='medicines')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Medicine'
        verbose_name_plural = 'Medicines'

    def __str__(self):
        return f"{self.name} ({self.strength})"

    @property
    def needs_reorder(self):
        return self.quantity <= self.reorder_level

    @property
    def total_value(self):
        return self.quantity * self.unit_price

    def save(self, *args, **kwargs):
        if not self.medicine_id:
            self.medicine_id = generate_medicine_id()
        super().save(*args, **kwargs)

# ==================== HOSPITAL FACILITY MODEL ====================
class HospitalFacility(models.Model):
    FACILITY_TYPES = [
        ('ward', 'Ward'),
        ('operation_theater', 'Operation Theater'),
        ('icu', 'ICU'),
        ('emergency', 'Emergency Room'),
        ('consultation', 'Consultation Room'),
        ('laboratory', 'Laboratory'),
        ('imaging', 'Imaging Center'),
        ('pharmacy', 'Pharmacy'),
        ('admin', 'Administration'),
        ('other', 'Other'),
    ]

    STATUS_CHOICES = [
        ('available', 'Available'),
        ('occupied', 'Occupied'),
        ('maintenance', 'Under Maintenance'),
        ('cleaning', 'Cleaning'),
    ]

    name = models.CharField(max_length=200)
    facility_type = models.CharField(max_length=50, choices=FACILITY_TYPES)
    department = models.ForeignKey('Department', on_delete=models.SET_NULL, null=True, blank=True)
    location = models.CharField(max_length=200)
    floor = models.CharField(max_length=50, blank=True)
    room_number = models.CharField(max_length=50, blank=True)
    capacity = models.IntegerField(default=1)
    current_occupancy = models.IntegerField(default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='available')
    equipment = models.TextField(blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Hospital Facilities"
        ordering = ['floor', 'room_number']

    def __str__(self):
        return f"{self.name} ({self.get_facility_type_display()}) - {self.location}"


# ==================== RESOURCE MODEL ====================
class Resource(models.Model):
    RESOURCE_TYPES = [
        ('equipment', 'Medical Equipment'),
        ('supply', 'Medical Supply'),
        ('furniture', 'Furniture'),
        ('technology', 'Technology'),
        ('vehicle', 'Vehicle'),
        ('other', 'Other'),
    ]

    STATUS_CHOICES = [
        ('available', 'Available'),
        ('in_use', 'In Use'),
        ('maintenance', 'Under Maintenance'),
        ('repair', 'Needs Repair'),
        ('disposed', 'Disposed'),
    ]

    name = models.CharField(max_length=200)
    resource_type = models.CharField(max_length=50, choices=RESOURCE_TYPES)
    category = models.CharField(max_length=100, blank=True)
    serial_number = models.CharField(max_length=100, blank=True, unique=True)
    model = models.CharField(max_length=100, blank=True)
    manufacturer = models.CharField(max_length=100, blank=True)
    purchase_date = models.DateField(null=True, blank=True)
    purchase_cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    current_value = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    location = models.ForeignKey(HospitalFacility, on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='available')
    maintenance_schedule = models.CharField(max_length=100, blank=True)
    last_maintenance = models.DateField(null=True, blank=True)
    next_maintenance = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} - {self.get_resource_type_display()}"


# ==================== STAFF MODEL ====================
class Staff(models.Model):
    STAFF_TYPES = [
        ('nurse', 'Nurse'),
        ('technician', 'Technician'),
        ('receptionist', 'Receptionist'),
        ('cleaner', 'Cleaner'),
        ('security', 'Security'),
        ('administrative', 'Administrative'),
        ('other', 'Other'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='staff_profile')
    staff_id = models.CharField(max_length=50, unique=True)
    staff_type = models.CharField(max_length=50, choices=STAFF_TYPES)
    department = models.ForeignKey('Department', on_delete=models.SET_NULL, null=True, blank=True)
    qualification = models.CharField(max_length=200, blank=True)
    experience = models.IntegerField(default=0)
    date_of_joining = models.DateField(default=get_default_date)
    shift_timing = models.CharField(max_length=100, blank=True)
    emergency_contact = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.get_full_name()} - {self.get_staff_type_display()}"

    def get_full_name(self):
        full_name = self.user.get_full_name()
        if not full_name or full_name.strip() == '':
            return self.user.username
        return full_name

    def save(self, *args, **kwargs):
        if not self.staff_id:
            self.staff_id = f"STAFF-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

