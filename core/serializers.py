# backend/core/serializers.py
from rest_framework import serializers
from django.contrib.auth.models import User
from django.utils import timezone

from decimal import Decimal

from datetime import date, timedelta
from .models import (
    Department, Appointment, MedicalRecord, Prescription,
    Billing, HealthEducation,  DoctorProfile, PatientProfile,
    Pharmacy, Medicine,  PharmacistProfile,
    HospitalFacility, Resource, Staff
)
from datetime import datetime
import re
from decimal import Decimal
import uuid
import json


# ==================== UTILITY & BASE SERIALIZERS ====================



class UserSerializer(serializers.ModelSerializer):
    user_type = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name', 'is_active', 'user_type', 'is_staff',
                  'is_superuser']
        extra_kwargs = {'password': {'write_only': True}}

    def get_user_type(self, obj):
        # Check groups first
        if obj.groups.filter(name='Doctor').exists():
            return 'doctor'
        elif obj.groups.filter(name='Patient').exists():
            return 'patient'
        elif obj.groups.filter(name='Admin').exists():
            return 'admin'
        elif obj.groups.filter(name='Staff').exists():
            return 'staff'
        elif obj.groups.filter(name='Pharmacist').exists():
            return 'pharmacist'
        # Fallback to Django's is_superuser/is_staff
        elif obj.is_superuser:
            return 'admin'
        elif obj.is_staff:
            return 'staff'
        return 'patient'  # Default


class UserCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True)
    user_type = serializers.CharField(write_only=True)

    class Meta:
        model = User
        fields = ['username', 'email', 'first_name', 'last_name', 'password', 'user_type']

    def create(self, validated_data):
        user_type = validated_data.pop('user_type')
        user = User.objects.create_user(**validated_data)
        return user


# core/serializers.py
class DepartmentSerializer(serializers.ModelSerializer):
    doctors = serializers.SerializerMethodField()
    doctor_count = serializers.SerializerMethodField()
    department_head = serializers.SerializerMethodField()

    class Meta:
        model = Department
        fields = '__all__'

    def get_doctors(self, obj):
        """Get all doctors for this department"""
        # Get all doctors (linked + by specialization)
        all_doctors = obj.all_doctors

        return DoctorProfileLiteSerializer(all_doctors, many=True).data

    def get_doctor_count(self, obj):
        """Get count of all doctors for this department"""
        return obj.doctor_count_display

    def get_department_head(self, obj):
        """Get department head information"""
        if obj.head_of_department:
            return {
                'id': obj.head_of_department.id,
                'name': obj.head_of_department.full_name,
                'specialization': obj.head_of_department.specialization
            }
        return None

# core/serializers.py
class DoctorProfileLiteSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    email = serializers.SerializerMethodField()

    class Meta:
        model = DoctorProfile
        fields = ['id', 'full_name', 'specialization', 'qualification',
                  'years_of_experience', 'consultation_fee', 'rating',
                  'is_available', 'phone', 'email', 'department']

    def get_email(self, obj):
        return obj.user.email if obj.user else None


# ==================== COMPACT SERIALIZERS (FOR RELATIONSHIPS) ====================

class PatientProfileCompactSerializer(serializers.ModelSerializer):
    """Compact serializer for patient profile lists"""
    full_name = serializers.SerializerMethodField()
    age = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()
    contact_number = serializers.CharField(read_only=True)

    class Meta:
        model = PatientProfile
        fields = [
            'id', 'full_name', 'date_of_birth', 'age',
            'gender', 'blood_group', 'email',
            'contact_number', 'patient_id'
        ]

    def get_full_name(self, obj):
        if obj.user:
            return obj.user.get_full_name()
        return obj.full_name or ""

    def get_age(self, obj):
        if obj.date_of_birth:
            today = date.today()
            age = today.year - obj.date_of_birth.year
            if (today.month, today.day) < (obj.date_of_birth.month, obj.date_of_birth.day):
                age -= 1
            return age
        return None

    def get_email(self, obj):
        return obj.user.email if obj.user else ""


class DoctorProfileCompactSerializer(serializers.ModelSerializer):
    """Compact serializer for doctor profile lists"""
    full_name = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()

    class Meta:
        model = DoctorProfile
        fields = ['id', 'full_name', 'specialization', 'email', 'license_number', 'is_available']

    def get_full_name(self, obj):
        if obj.user:
            return f"Dr. {obj.user.get_full_name()}"
        return obj.full_name or ""

    def get_email(self, obj):
        return obj.user.email if obj.user else ""


# ==================== MAIN MODEL SERIALIZERS ====================

# MedicalRecordSerializer
class MedicalRecordSerializer(serializers.ModelSerializer):
    """Serializer for MedicalRecord model"""
    patient_name = serializers.SerializerMethodField()
    doctor_name = serializers.SerializerMethodField()
    date_display = serializers.SerializerMethodField()

    class Meta:
        model = MedicalRecord
        fields = '__all__'

    def get_patient_name(self, obj):
        if obj.patient and hasattr(obj.patient, 'user'):
            return obj.patient.user.get_full_name()
        elif hasattr(obj.patient, 'full_name'):
            return obj.patient.full_name
        return ""

    def get_doctor_name(self, obj):
        if obj.doctor and hasattr(obj.doctor, 'user'):
            return f"Dr. {obj.doctor.user.get_full_name()}"
        elif hasattr(obj.doctor, 'full_name'):
            return f"Dr. {obj.doctor.full_name}"
        return ""

    def get_date_display(self, obj):
        """Get formatted date"""
        if obj.date:
            return obj.date.strftime('%B %d, %Y')
        return ""


# Prescription Serializers
class PrescriptionSerializer(serializers.ModelSerializer):
    # Read-only display fields
    doctor_name = serializers.SerializerMethodField()
    patient_name = serializers.SerializerMethodField()
    pharmacy_name = serializers.SerializerMethodField()
    doctor_specialization = serializers.SerializerMethodField()
    patient_age = serializers.SerializerMethodField()
    patient_gender = serializers.SerializerMethodField()
    patient_contact = serializers.SerializerMethodField()


    # Add patient and doctor details for admin view
    patient_details = serializers.SerializerMethodField()
    doctor_details = serializers.SerializerMethodField()
    pharmacy_details = serializers.SerializerMethodField()

    # Medicines with proper structure
    medicines_display = serializers.SerializerMethodField()

    # Calculated fields
    total_items = serializers.SerializerMethodField()
    formatted_total_amount = serializers.SerializerMethodField()
    formatted_prescribed_date = serializers.SerializerMethodField()
    formatted_valid_until = serializers.SerializerMethodField()

    # Make medicines field writable but also provide structured display
    medicines = serializers.SerializerMethodField()

    class Meta:
        model = Prescription
        fields = [
            # Basic fields
            'id', 'prescription_id', 'patient', 'patient_name', 'patient_details',
            'doctor', 'doctor_name', 'doctor_details', 'doctor_specialization',
            'diagnosis', 'instructions', 'notes', 'status',
            'patient_age', 'patient_gender', 'patient_contact',

            # Medicines
            'medicines', 'medicines_display', 'total_items',

            # Dates
            'prescribed_date', 'formatted_prescribed_date',
            'valid_until', 'formatted_valid_until', 'next_followup',

            # Pharmacy
            'pharmacy', 'pharmacy_name', 'pharmacy_details', 'sent_to_pharmacy_at',
            'dispensed_at', 'dispensed_by', 'pharmacy_notes',

            # Totals (from model)
            'total_amount', 'total_quantity', 'total_medicines',
            'total_days', 'total_dosage_units',

            # Calculated
            'formatted_total_amount',

            # Timestamps
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'prescription_id', 'doctor', 'created_at', 'updated_at',
            'total_amount', 'total_quantity', 'total_medicines',
            'total_days', 'total_dosage_units',
            'sent_to_pharmacy_at', 'dispensed_at'
        ]


    def get_medicines(self, obj):
        """Ensure medicines is always a list in serialized output"""
        if obj.medicines is None:
            return []

        if isinstance(obj.medicines, list):
            return obj.medicines

        if isinstance(obj.medicines, str):
            try:
                parsed = json.loads(obj.medicines)
                if isinstance(parsed, list):
                    return parsed
                elif isinstance(parsed, dict):
                    return [parsed]
                else:
                    return []
            except:
                return []

        if isinstance(obj.medicines, dict):
            return [obj.medicines]

        return []

    # Add this method to ensure proper JSON serialization
    def to_representation(self, instance):
        representation = super().to_representation(instance)

        # Ensure medicines is properly serialized
        if 'medicines' in representation:
            representation['medicines'] = self.get_medicines(instance)

        return representation



    def get_doctor_name(self, obj):
        if obj.doctor:
            return f"Dr. {obj.doctor.full_name}"
        return ""

    def get_patient_name(self, obj):
        if obj.patient:
            return obj.patient.full_name
        return ""

    def get_pharmacy_name(self, obj):
        if obj.pharmacy:
            return obj.pharmacy.name
        return None


    def get_patient_age(self, obj):
        if obj.patient and hasattr(obj.patient, 'date_of_birth'):
            if obj.patient.date_of_birth:
                today = date.today()
                age = today.year - obj.patient.date_of_birth.year
                if (today.month, today.day) < (obj.patient.date_of_birth.month, obj.patient.date_of_birth.day):
                    age -= 1
                return age
        return None

    def get_patient_gender(self, obj):
        if obj.patient:
            return obj.patient.gender
        return None

    def get_patient_contact(self, obj):
        if obj.patient:
            return obj.patient.contact_number
        return None



    def get_doctor_specialization(self, obj):
        if obj.doctor:
            return obj.doctor.specialization
        return ""

    def get_patient_details(self, obj):
        if obj.patient:
            return {
                'id': obj.patient.id,
                'full_name': obj.patient.full_name,
                'patient_id': obj.patient.patient_id,
                'age': obj.patient.age,
                'gender': obj.patient.gender,
                'contact_number': obj.patient.contact_number,
                'email': obj.patient.user.email if obj.patient.user else None,
                'allergies': obj.patient.allergies,
                'chronic_conditions': obj.patient.chronic_conditions,
            }
        return None

    def get_doctor_details(self, obj):
        if obj.doctor:
            return {
                'id': obj.doctor.id,
                'full_name': obj.doctor.full_name,
                'specialization': obj.doctor.specialization,
                'license_number': obj.doctor.license_number,
                'qualification': obj.doctor.qualification,
                'consultation_fee': float(obj.doctor.consultation_fee) if obj.doctor.consultation_fee else 0,
            }
        return None

    def get_pharmacy_details(self, obj):
        if obj.pharmacy:
            return {
                'id': obj.pharmacy.id,
                'name': obj.pharmacy.name,
                'location': obj.pharmacy.location,
                'phone': obj.pharmacy.phone,
                'email': obj.pharmacy.email,
                'in_charge': obj.pharmacy.in_charge,
            }
        return None

    def get_medicines_display(self, obj):
        """Provide structured medicine data for display"""
        # FIX: Ensure medicines is always an array
        medicines_data = []

        if obj.medicines:
            if isinstance(obj.medicines, list):
                medicines_data = obj.medicines
            elif isinstance(obj.medicines, str):
                try:
                    medicines_data = json.loads(obj.medicines)
                except:
                    medicines_data = []
            elif obj.medicines:
                medicines_data = [obj.medicines]

        if not isinstance(medicines_data, list):
            medicines_data = []

        structured_medicines = []
        for i, med in enumerate(medicines_data, 1):
            if isinstance(med, dict):
                medicine_info = {
                    'index': i,
                    'medicine_id': med.get('medicine_id'),
                    'medicine_name': med.get('medicine_name', 'Unknown Medicine'),
                    'generic_name': med.get('generic_name', ''),
                    'brand': med.get('brand', ''),
                    'category': med.get('category', ''),
                    'strength': med.get('strength', ''),
                    'form': med.get('form', ''),
                    'dosage': med.get('dosage', ''),
                    'frequency': med.get('frequency_display', med.get('frequency', 'Once daily')),
                    'timing': med.get('timing_display', med.get('timing', 'Morning & Evening')),
                    'duration': f"{med.get('duration', '')} {med.get('duration_unit', 'days')}",
                    'quantity': med.get('quantity', 1),
                    'unit_price': float(med.get('unit_price', 0)),
                    'total_price': float(med.get('total_price', 0)),
                    'route': med.get('route_display', med.get('route', 'Oral')),
                    'special_instructions': med.get('special_instructions', 'Take as directed'),
                    'take_with_food': med.get('take_with_food_display', med.get('take_with_food', 'After meal')),
                    'start_date': med.get('start_date'),
                    'end_date': med.get('end_date'),
                    'requires_prescription': med.get('requires_prescription', True),
                }
            else:
                medicine_info = {
                    'index': i,
                    'medicine_name': str(med),
                    'dosage': '',
                    'frequency': 'Once daily',
                    'duration': '',
                    'quantity': 1,
                    'unit_price': 0,
                    'total_price': 0,
                }

            structured_medicines.append(medicine_info)

        return structured_medicines

    def get_total_items(self, obj):
        if obj.medicines:
            if isinstance(obj.medicines, list):
                return len(obj.medicines)
            elif isinstance(obj.medicines, str):
                try:
                    medicines = json.loads(obj.medicines)
                    return len(medicines) if isinstance(medicines, list) else 0
                except:
                    return 0
        return 0

    def get_formatted_total_amount(self, obj):
        if obj.total_amount:
            return f"₹{float(obj.total_amount):.2f}"
        return "₹0.00"

    def get_formatted_prescribed_date(self, obj):
        if obj.prescribed_date:
            return obj.prescribed_date.strftime('%d %b %Y')
        return None


    def get_formatted_valid_until(self, obj):
        from django.utils.dateparse import parse_datetime, parse_date
        import datetime

        valid_until = obj.valid_until

        if not valid_until:
            return None

        try:
            # If it's already a datetime object
            if hasattr(valid_until, 'strftime'):
                return valid_until.strftime('%d %b %Y')

            # If it's a string
            if isinstance(valid_until, str):
                # Try to parse as datetime
                dt = parse_datetime(valid_until)
                if dt is None:
                    # Try to parse as date
                    d = parse_date(valid_until)
                    if d:
                        dt = datetime.datetime.combine(d, datetime.time())

                if dt:
                    return dt.strftime('%d %b %Y')
                else:
                    # Return the string as-is if we can't parse it
                    return valid_until

            return None
        except Exception as e:
            # Log the error but don't crash
            print(f"Error formatting valid_until: {e}")
            return str(valid_until)


    # In PrescriptionUpdateSerializer class
    def validate_valid_until(self, value):
        """Ensure valid_until is properly parsed"""
        if isinstance(value, str):
            from django.utils.dateparse import parse_date

            # Try to parse the date string
            parsed_date = parse_date(value)
            if parsed_date:
                return parsed_date

            # If it's already in a proper format, Django might handle it
            # Let Django's DateTimeField handle the parsing
        return value


class PrescriptionCreateSerializer(serializers.ModelSerializer):
    """Serializer for prescription creation with full patient details"""
    medicines = serializers.JSONField()

    # Include patient as an object, not just ID
    patient = serializers.SerializerMethodField()
    doctor = serializers.PrimaryKeyRelatedField(
        queryset=DoctorProfile.objects.all(),
        required=False
    )

    class Meta:
        model = Prescription
        fields = [
            'id', 'prescription_id', 'patient', 'doctor', 'diagnosis', 'instructions', 'notes',
            'medicines', 'prescribed_date', 'valid_until', 'next_followup',
            'status', 'pharmacy', 'total_amount', 'total_medicines'
        ]
        read_only_fields = ['id', 'prescription_id', 'doctor', 'total_amount', 'total_medicines']

    def get_patient(self, obj):
        """Return full patient details"""
        if obj.patient:
            return {
                'id': obj.patient.id,
                'full_name': obj.patient.full_name,
                'patient_id': obj.patient.patient_id,
                'date_of_birth': obj.patient.date_of_birth,
                'age': obj.patient.age,
                'gender': obj.patient.gender,
                'blood_group': obj.patient.blood_group,
                'contact_number': obj.patient.contact_number,
                'email': obj.patient.user.email if obj.patient.user else None,
                'emergency_contact': obj.patient.emergency_contact,
                'address': obj.patient.address,
            }
        return None

    def validate_medicines(self, value):
        """Validate medicines for creation"""
        if not isinstance(value, list):
            raise serializers.ValidationError("Medicines must be a list")

        if len(value) == 0:
            raise serializers.ValidationError("At least one medicine is required")

        for i, item in enumerate(value):
            medicine_id = item.get('medicine_id') or item.get('medicine')

            if not medicine_id:
                raise serializers.ValidationError(f"Medicine at index {i} must have a medicine_id")

            try:
                medicine = Medicine.objects.get(id=medicine_id)

                # Add medicine details
                item['medicine_id'] = medicine_id
                item['medicine_name'] = medicine.name
                item['generic_name'] = medicine.generic_name or ''
                item['strength'] = medicine.strength or ''
                item['category'] = medicine.category
                item['unit_price'] = float(medicine.unit_price)

                # Calculate total price
                quantity = int(item.get('quantity', 1))
                item['quantity'] = quantity
                item['total_price'] = quantity * float(medicine.unit_price)

            except Medicine.DoesNotExist:
                raise serializers.ValidationError(f"Medicine with ID {medicine_id} does not exist")
            except (ValueError, TypeError) as e:
                raise serializers.ValidationError(f"Invalid data at index {i}: {str(e)}")

        return value

    def create(self, validated_data):
        request = self.context.get('request')
        if not request:
            raise serializers.ValidationError("Request context is required")

        # Get doctor profile
        try:
            doctor_profile = DoctorProfile.objects.get(user=request.user)
        except DoctorProfile.DoesNotExist:
            doctor_profile = DoctorProfile.objects.create(
                user=request.user,
                full_name=f"{request.user.first_name} {request.user.last_name}".strip() or request.user.username,
                specialization="General Practitioner",
                license_number=f"DOC-{request.user.id}-{date.today().year}",
                is_available=True,
                consultation_fee=500.00
            )

        validated_data['doctor'] = doctor_profile
        medicines_data = validated_data.pop('medicines', [])

        # Calculate totals
        total_quantity = 0
        total_amount = 0.0

        for medicine in medicines_data:
            quantity = medicine.get('quantity', 0)
            if isinstance(quantity, (int, float)):
                total_quantity += quantity

            unit_price = medicine.get('unit_price', 0)
            try:
                unit_price = float(unit_price)
                total_price = quantity * unit_price
                medicine['total_price'] = total_price
                total_amount += total_price
            except (ValueError, TypeError):
                medicine['total_price'] = 0

        # Create prescription
        prescription = Prescription.objects.create(
            **validated_data,
            medicines=medicines_data,
            total_quantity=total_quantity,
            total_amount=total_amount,
            total_medicines=len(medicines_data)
        )

        return prescription


class PrescriptionUpdateSerializer(serializers.ModelSerializer):
    """Serializer for updating prescriptions"""
    medicines = serializers.JSONField(required=False)

    class Meta:
        model = Prescription
        fields = [
            'id', 'diagnosis', 'instructions', 'notes',
            'medicines', 'status', 'valid_until', 'next_followup',
            'pharmacy', 'send_to_pharmacy', 'prescribed_date'
        ]
        read_only_fields = ['id']

    def validate_medicines(self, value):
        """Validate medicines for update"""
        if not value:
            return value

        if not isinstance(value, list):
            raise serializers.ValidationError("Medicines must be a list")

        for i, item in enumerate(value):
            if not isinstance(item, dict):
                raise serializers.ValidationError(f"Medicine at index {i} must be a dictionary")

            # Validate required fields
            if 'medicine_id' not in item and 'id' not in item:
                raise serializers.ValidationError(f"Medicine at index {i} must have a medicine_id or id")

            medicine_id = item.get('medicine_id') or item.get('id')

            # Check if medicine exists
            try:
                medicine = Medicine.objects.get(id=medicine_id)

                # Add medicine details if missing
                if 'medicine_name' not in item:
                    item['medicine_name'] = medicine.name
                if 'unit_price' not in item:
                    item['unit_price'] = float(medicine.unit_price)

                # Calculate total price
                quantity = item.get('quantity', 1)
                unit_price = item.get('unit_price', 0)
                try:
                    quantity = float(quantity)
                    unit_price = float(unit_price)
                    item['total_price'] = quantity * unit_price
                except (ValueError, TypeError):
                    item['total_price'] = 0

            except Medicine.DoesNotExist:
                # Allow medicines that don't exist in database (for legacy data)
                pass

        return value

    def update(self, instance, validated_data):
        # Handle medicines separately
        medicines_data = validated_data.pop('medicines', None)

        # Update other fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        # If medicines are provided, update them
        if medicines_data is not None:
            instance.medicines = medicines_data

            # Recalculate totals
            total_quantity = 0
            total_amount = 0.0

            for medicine in medicines_data:
                quantity = medicine.get('quantity', 0)
                if isinstance(quantity, (int, float)):
                    total_quantity += quantity

                # Add total price if not present
                if 'total_price' not in medicine:
                    unit_price = medicine.get('unit_price', 0)
                    try:
                        unit_price = float(unit_price)
                        total_price = quantity * unit_price
                        medicine['total_price'] = total_price
                        total_amount += total_price
                    except (ValueError, TypeError):
                        medicine['total_price'] = 0
                else:
                    total_amount += float(medicine.get('total_price', 0))

            instance.total_quantity = total_quantity
            instance.total_amount = total_amount
            instance.total_medicines = len(medicines_data)

        instance.updated_at = timezone.now()
        instance.save()

        return instance


# PatientProfileSerializer - UPDATED to match your model
class PatientProfileSerializer(serializers.ModelSerializer):
    """Serializer for PatientProfile model - MATCHING YOUR MODEL FIELDS"""
    user = UserSerializer(read_only=True)
    age = serializers.SerializerMethodField()
    full_name = serializers.SerializerMethodField()
    bmi = serializers.SerializerMethodField()
    bmi_category = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()

    # Medical records and prescriptions - READ ONLY
    medical_records = MedicalRecordSerializer(many=True, read_only=True, source='medicalrecord_set')
    prescriptions = PrescriptionSerializer(many=True, read_only=True, source='prescription_set')

    class Meta:
        model = PatientProfile
        fields = [
            'id', 'user', 'full_name', 'date_of_birth', 'age',
            'gender', 'blood_group', 'height', 'weight', 'bmi', 'bmi_category',
            'emergency_contact', 'emergency_contact_name', 'address',
            'allergies', 'chronic_conditions',
            'insurance_provider', 'insurance_policy_number',
            'patient_id', 'created_at', 'email', 'contact_number',
            'stripe_customer_id', 'medical_records', 'prescriptions'
        ]
        read_only_fields = [
            'id', 'user', 'patient_id', 'created_at',
            'age', 'email', 'stripe_customer_id',
            'medical_records', 'prescriptions'
        ]

    def validate_gender(self, value):
        """Ensure gender is properly capitalized"""
        if value:
            value = value.strip()
            # Capitalize first letter
            capitalized = value[0].upper() + value[1:].lower() if value else value
            if capitalized not in ['Male', 'Female', 'Other']:
                raise serializers.ValidationError("Gender must be Male, Female, or Other")
            return capitalized
        return 'Other'  # Default value from model

    def validate_height(self, value):
        """Validate height (in cm)"""
        if value is not None:
            if value < 30 or value > 250:
                raise serializers.ValidationError("Height must be between 30-250 cm")
        return value

    def validate_weight(self, value):
        """Validate weight (in kg)"""
        if value is not None:
            if value < 2 or value > 300:
                raise serializers.ValidationError("Weight must be between 2-300 kg")
        return value

    def validate_contact_number(self, value):
        """Validate contact number format"""
        if value:
            import re
            phone_regex = r'^[\+]?[0-9\s\-\(\)]{10,15}$'
            if not re.match(phone_regex, value):
                raise serializers.ValidationError(
                    "Enter a valid phone number (10-15 digits)"
                )
        return value

    def get_full_name(self, obj):
        if obj.user and (obj.user.first_name or obj.user.last_name):
            return obj.user.get_full_name()
        return obj.full_name or ""

    def get_age(self, obj):
        if obj.date_of_birth:
            today = date.today()
            age = today.year - obj.date_of_birth.year
            if (today.month, today.day) < (obj.date_of_birth.month, obj.date_of_birth.day):
                age -= 1
            return age
        return None

    def get_bmi(self, obj):
        if obj.height and obj.weight:
            # BMI = weight(kg) / (height(m) * height(m))
            height_m = obj.height / 100  # convert cm to meters
            return round(obj.weight / (height_m * height_m), 1)
        return None

    def get_bmi_category(self, obj):
        bmi = self.get_bmi(obj)
        if bmi:
            if bmi < 18.5:
                return "Underweight"
            elif 18.5 <= bmi < 25:
                return "Normal"
            elif 25 <= bmi < 30:
                return "Overweight"
            else:
                return "Obese"
        return None

    def get_email(self, obj):
        return obj.user.email if obj.user else ""

class DoctorProfileSerializer(serializers.ModelSerializer):
    """Doctor profile serializer with full name"""
    full_name = serializers.CharField(read_only=True)  # Remove source parameter
    user_details = serializers.SerializerMethodField()
    department_name = serializers.CharField(source='department.name', read_only=True, allow_null=True)

    class Meta:
        model = DoctorProfile
        fields = [
            'id', 'full_name', 'specialization', 'qualification',
            'years_of_experience', 'consultation_fee', 'license_number',
            'hospital', 'phone', 'address', 'bio', 'rating', 'is_available',
            'is_active', 'working_days', 'working_hours', 'department',
            'department_name', 'user_details', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'full_name']

    def get_user_details(self, obj):
        if obj.user:
            return {
                'id': obj.user.id,
                'username': obj.user.username,
                'email': obj.user.email,
                'first_name': obj.user.first_name,
                'last_name': obj.user.last_name,
                'is_active': obj.user.is_active,
                'date_joined': obj.user.date_joined
            }
        return None


# Appointment Serializer - ENHANCED FOR DOCTOR DASHBOARD
class AppointmentSerializer(serializers.ModelSerializer):
    # Add nested serializers for patient and doctor objects
    patient = PatientProfileCompactSerializer(read_only=True)
    doctor = DoctorProfileCompactSerializer(read_only=True)

    # For writable fields
    patient_id = serializers.PrimaryKeyRelatedField(
        queryset=PatientProfile.objects.all(),
        source='patient',
        write_only=True,
        required=False
    )
    doctor_id = serializers.PrimaryKeyRelatedField(
        queryset=DoctorProfile.objects.all(),
        source='doctor',
        write_only=True,
        required=False
    )

    # Existing computed fields
    doctor_name = serializers.SerializerMethodField()
    patient_name = serializers.SerializerMethodField()
    specialization = serializers.SerializerMethodField()
    doctor_fee = serializers.SerializerMethodField()
    consultation_fee = serializers.SerializerMethodField()
    patient_age = serializers.SerializerMethodField()
    patient_gender = serializers.SerializerMethodField()
    patient_contact = serializers.SerializerMethodField()
    appointment_time_display = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = [
            # Basic fields
            'id', 'appointment_id', 'doctor', 'patient', 'patient_id', 'doctor_id',
            'appointment_date', 'appointment_time', 'appointment_time_display',
            'reason', 'symptoms', 'duration', 'status', 'notes',

            # Payment and system fields
            'payment_status', 'created_at', 'updated_at', 'cancelled_by', 'cancelled_at',

            # Computed fields
            'doctor_name', 'patient_name', 'specialization',
            'doctor_fee', 'consultation_fee', 'patient_age', 'patient_gender',
            'patient_contact'
        ]
        read_only_fields = ['status', 'created_at', 'updated_at', 'appointment_id']

    def get_doctor_name(self, obj):
        if obj.doctor:
            return f"Dr. {obj.doctor.full_name}"
        return ""

    def get_patient_name(self, obj):
        if obj.patient:
            return obj.patient.full_name
        return ""

    def get_specialization(self, obj):
        if obj.doctor:
            return obj.doctor.specialization
        return ""

    def get_doctor_fee(self, obj):
        if obj.doctor and hasattr(obj.doctor, 'consultation_fee'):
            return float(obj.doctor.consultation_fee)
        return 500.00

    def get_consultation_fee(self, obj):
        return self.get_doctor_fee(obj)

    def get_patient_age(self, obj):
        if obj.patient and hasattr(obj.patient, 'date_of_birth'):
            if obj.patient.date_of_birth:
                today = date.today()
                age = today.year - obj.patient.date_of_birth.year
                if (today.month, today.day) < (obj.patient.date_of_birth.month, obj.patient.date_of_birth.day):
                    age -= 1
                return age
        return None

    def get_patient_gender(self, obj):
        if obj.patient:
            return obj.patient.gender
        return None

    def get_patient_contact(self, obj):
        if obj.patient:
            return obj.patient.contact_number
        return None

    def get_appointment_time_display(self, obj):
        if obj.appointment_time:
            return obj.appointment_time.strftime('%I:%M %p')
        return ""


# ==================== LEGACY SERIALIZERS (Backward Compatibility) ====================

class AppointmentLegacySerializer(serializers.ModelSerializer):
    doctor_name = serializers.SerializerMethodField()
    patient_name = serializers.SerializerMethodField()
    specialization = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = [
            'id', 'doctor', 'patient', 'appointment_date', 'appointment_time',
            'reason', 'symptoms', 'duration', 'status', 'created_at',
            'doctor_name', 'patient_name', 'specialization'
        ]
        read_only_fields = ['status', 'created_at']

    def get_doctor_name(self, obj):
        if obj.doctor:
            return f"Dr. {obj.doctor.full_name}"
        return ""

    def get_patient_name(self, obj):
        if obj.patient:
            return obj.patient.full_name
        return ""

    def get_specialization(self, obj):
        if obj.doctor:
            return obj.doctor.specialization
        return ""


class AppointmentCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating appointments"""
    doctor_id = serializers.IntegerField(write_only=True)
    appointment_date = serializers.DateField()
    appointment_time = serializers.TimeField(format='%H:%M')
    symptoms = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = Appointment
        fields = ['doctor_id', 'appointment_date', 'appointment_time',
                  'reason', 'duration', 'symptoms']

    def validate(self, data):
        # Check if doctor exists and is available
        doctor_id = data.get('doctor_id')
        try:
            doctor = DoctorProfile.objects.get(id=doctor_id)
            if not doctor.is_available:
                raise serializers.ValidationError("Doctor is not available for appointments")
        except DoctorProfile.DoesNotExist:
            raise serializers.ValidationError("Doctor not found")

        # Check if slot is available
        appointment_date = data.get('appointment_date')
        appointment_time = data.get('appointment_time')

        # Format time as string for comparison
        time_str = appointment_time.strftime('%H:%M') if hasattr(appointment_time, 'strftime') else str(
            appointment_time)

        existing = Appointment.objects.filter(
            doctor=doctor,
            appointment_date=appointment_date,
            appointment_time=time_str,
            status__in=['Scheduled', 'Confirmed', 'scheduled', 'confirmed']
        ).exists()

        if existing:
            raise serializers.ValidationError("This time slot is already booked")

        return data

    def create(self, validated_data):
        # Extract doctor_id
        doctor_id = validated_data.pop('doctor_id')
        doctor = DoctorProfile.objects.get(id=doctor_id)

        # Get patient from request user
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            raise serializers.ValidationError("User not authenticated")

        patient = PatientProfile.objects.get(user=request.user)

        # Create appointment
        appointment = Appointment.objects.create(
            patient=patient,
            doctor=doctor,
            appointment_date=validated_data.get('appointment_date'),
            appointment_time=validated_data.get('appointment_time'),
            reason=validated_data.get('reason', 'Regular Checkup'),
            duration=validated_data.get('duration', '30'),
            symptoms=validated_data.get('symptoms', ''),
            status='Scheduled'
        )

        # Create billing record
        Billing.objects.create(
            patient=patient,
            appointment=appointment,
            amount=doctor.consultation_fee or 500.00,
            total_amount=doctor.consultation_fee or 500.00,
            status='pending',
            due_date=appointment.appointment_date
        )

        return appointment


# Medical Record Serializers (Legacy)
class MedicalRecordLegacySerializer(serializers.ModelSerializer):
    patient_name = serializers.SerializerMethodField()
    doctor_name = serializers.SerializerMethodField()

    class Meta:
        model = MedicalRecord
        fields = '__all__'

    def get_patient_name(self, obj):
        if obj.patient:
            return obj.patient.full_name
        return ""

    def get_doctor_name(self, obj):
        if obj.doctor:
            return f"Dr. {obj.doctor.full_name}"
        return ""


# Prescription Serializers (Legacy)
class PrescriptionLegacySerializer(serializers.ModelSerializer):
    patient_name = serializers.SerializerMethodField()
    doctor_name = serializers.SerializerMethodField()
    medication_details = serializers.SerializerMethodField()

    class Meta:
        model = Prescription
        fields = '__all__'

    def get_patient_name(self, obj):
        if obj.patient:
            return obj.patient.full_name
        return ""

    def get_doctor_name(self, obj):
        if obj.doctor:
            return f"Dr. {obj.doctor.full_name}"
        return ""

    def get_medication_details(self, obj):
        return f"{obj.medication_name} - {obj.dosage} ({obj.frequency})"


# Billing Serializers (Legacy)
class BillingLegacySerializer(serializers.ModelSerializer):
    patient_name = serializers.SerializerMethodField()
    appointment_details = serializers.SerializerMethodField()

    class Meta:
        model = Billing
        fields = '__all__'

    def get_patient_name(self, obj):
        if obj.patient:
            return obj.patient.full_name
        return ""

    def get_appointment_details(self, obj):
        if obj.appointment:
            return {
                'date': obj.appointment.appointment_date,
                'time': obj.appointment.appointment_time,
                'doctor': obj.appointment.doctor.full_name if obj.appointment.doctor else None
            }
        return None


# Health Education Serializers
class HealthEducationSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()
    category_display = serializers.CharField(source='get_category_display', read_only=True)
    level_display = serializers.CharField(source='get_level_display', read_only=True)
    read_time_display = serializers.SerializerMethodField()

    class Meta:
        model = HealthEducation
        fields = '__all__'

    def get_author_name(self, obj):
        if obj.author:
            return obj.author.get_full_name()
        return ""

    def get_read_time_display(self, obj):
        return f"{obj.estimated_read_time} min read"




class UserTypeSerializer(serializers.ModelSerializer):
    user_type = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name', 'user_type']

    def get_user_type(self, obj):
        if hasattr(obj, 'patientprofile'):
            return 'patient'
        elif hasattr(obj, 'doctorprofile'):
            return 'doctor'
        elif obj.is_staff or obj.groups.filter(name='Admin').exists():
            return 'admin'
        elif hasattr(obj, 'pharmacist_profile'):
            return 'pharmacist'
        return 'user'


# Dashboard Serializers
class DashboardStatsSerializer(serializers.Serializer):
    total_patients = serializers.IntegerField()
    total_doctors = serializers.IntegerField()
    total_appointments = serializers.IntegerField()
    today_appointments = serializers.IntegerField()
    pending_bills = serializers.IntegerField()
    total_revenue = serializers.DecimalField(max_digits=12, decimal_places=2)
    completed_appointments = serializers.IntegerField(required=False)
    active_doctors = serializers.IntegerField(required=False)
    recent_appointments = serializers.IntegerField(required=False)
    upcoming_appointments = serializers.IntegerField(required=False)
    active_patients = serializers.IntegerField(required=False)
    medical_records = serializers.IntegerField(required=False)


# Doctor Dashboard Serializer
class DoctorDashboardStatsSerializer(serializers.Serializer):
    total_appointments = serializers.IntegerField()
    today_appointments = serializers.IntegerField()
    total_patients = serializers.IntegerField()
    completed_appointments = serializers.IntegerField()
    pending_prescriptions = serializers.IntegerField()
    monthly_earnings = serializers.DecimalField(max_digits=12, decimal_places=2)
    patient_satisfaction = serializers.DecimalField(max_digits=5, decimal_places=1)
    upcoming_slots = serializers.IntegerField()
    new_patients_this_month = serializers.IntegerField()



# In your serializers.py, update the MedicineSerializer:
class MedicineSerializer(serializers.ModelSerializer):
    pharmacy_name = serializers.CharField(source='pharmacy.name', read_only=True)
    needs_reorder = serializers.BooleanField(read_only=True)
    total_value = serializers.SerializerMethodField()
    category_display = serializers.CharField(source='get_category_display', read_only=True)
    specialization_display = serializers.CharField(source='get_specialization_display', read_only=True)

    # Frontend compatibility fields
    medicine_type = serializers.CharField(source='category', read_only=True)
    is_available = serializers.BooleanField(default=True)

    def validate(self, data):
        print(f"🔍 Serializer validate data: {data}")  # Debug log
        return data

    def create(self, validated_data):
        print(f"🔍 Serializer create with data: {validated_data}")  # Debug log
        try:
            medicine = super().create(validated_data)
            print(f"✅ Medicine object created in DB: {medicine.id}")
            return medicine
        except Exception as e:
            print(f"❌ Error creating medicine in DB: {str(e)}")
            import traceback
            traceback.print_exc()
            raise e

    class Meta:
        model = Medicine
        fields = [
            'id', 'medicine_id', 'name', 'generic_name', 'brand', 'category',
            'category_display', 'specialization', 'specialization_display',
            'strength', 'form', 'quantity', 'unit_price', 'reorder_level',
            'expiry_date', 'batch_number', 'description', 'side_effects',
            'precautions', 'requires_prescription', 'is_available',
            'pharmacy', 'pharmacy_name', 'needs_reorder', 'total_value',
            'medicine_type', 'created_at', 'updated_at'
        ]
        read_only_fields = ('medicine_id', 'created_at', 'updated_at')

    def get_total_value(self, obj):
        if obj.quantity and obj.unit_price:
            return float(obj.quantity * obj.unit_price)
        return 0


# ==================== BILLING SERIALIZERS ====================

class BillingSerializer(serializers.ModelSerializer):
    """Serializer for Billing with Stripe integration"""
    patient = PatientProfileCompactSerializer(read_only=True)
    doctor = DoctorProfileCompactSerializer(read_only=True)
    patient_name = serializers.SerializerMethodField()
    appointment_details = serializers.SerializerMethodField()
    prescription_details = serializers.SerializerMethodField()
    billing_type_display = serializers.CharField(source='get_billing_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    status = serializers.CharField(read_only=True)
    payment_method_display = serializers.SerializerMethodField()
    formatted_total = serializers.SerializerMethodField()
    formatted_date = serializers.SerializerMethodField()
    items_count = serializers.SerializerMethodField()

    # Stripe payment info
    stripe_payment_info = serializers.SerializerMethodField()
    can_pay_online = serializers.SerializerMethodField()
    receipt_available = serializers.SerializerMethodField()

    # Doctor info
    doctor_name = serializers.SerializerMethodField()

    class Meta:
        model = Billing
        fields = [
            'id', 'billing_id', 'patient', 'patient_name',
            'appointment', 'prescription', 'doctor', 'doctor_name',
            'billing_type', 'billing_type_display',
            'amount', 'tax', 'discount', 'total_amount', 'formatted_total',
            'status', 'status_display', 'payment_method', 'payment_method_display',
            'issue_date', 'due_date', 'paid_date', 'formatted_date',
            'description', 'items', 'items_count', 'metadata', 'notes',
            'appointment_details', 'prescription_details',

            # Stripe fields
            'stripe_payment_intent_id', 'stripe_payment_status',
            'stripe_receipt_url', 'stripe_invoice_url',
            'stripe_payment_info', 'can_pay_online', 'receipt_available',

            'created_at', 'updated_at'
        ]
        read_only_fields = ['billing_id', 'created_at', 'updated_at',
                            'stripe_payment_intent_id', 'stripe_payment_status',
                            'stripe_receipt_url', 'stripe_invoice_url']

    def get_patient_name(self, obj):
        if obj.patient:
            return obj.patient.full_name
        return ""

    def get_doctor_name(self, obj):
        if obj.doctor:
            return f"Dr. {obj.doctor.full_name}"
        elif obj.appointment and obj.appointment.doctor:
            return f"Dr. {obj.appointment.doctor.full_name}"
        elif obj.prescription and obj.prescription.doctor:
            return f"Dr. {obj.prescription.doctor.full_name}"
        return ""

    def get_payment_method_display(self, obj):
        if obj.payment_method:
            return dict(Billing.PAYMENT_METHOD_CHOICES).get(obj.payment_method, obj.payment_method)
        return None

    def get_stripe_payment_info(self, obj):
        """Get Stripe payment information safely"""
        payment_info = {
            'payment_intent_id': obj.stripe_payment_intent_id,
            'payment_status': obj.stripe_payment_status,
            'receipt_url': obj.stripe_receipt_url,
            'invoice_url': obj.stripe_invoice_url,
            'last_updated': obj.updated_at.isoformat() if obj.updated_at else None,
        }

        # Remove None values
        return {k: v for k, v in payment_info.items() if v is not None}

    def get_can_pay_online(self, obj):
        # Bill can be paid online if it's pending and has amount > 0
        return obj.status == 'pending' and float(obj.total_amount) > 0

    def get_receipt_available(self, obj):
        return bool(obj.stripe_receipt_url)

    def get_items_count(self, obj):
        return len(obj.items) if obj.items else 0

    def get_appointment_details(self, obj):
        if obj.appointment:
            return {
                'id': obj.appointment.id,
                'date': obj.appointment.appointment_date,
                'time': obj.appointment.appointment_time.strftime('%I:%M %p'),
                'doctor_name': obj.appointment.doctor.full_name if obj.appointment.doctor else None,
                'reason': obj.appointment.reason
            }
        return None

    def get_prescription_details(self, obj):
        if obj.prescription:
            return {
                'id': obj.prescription.id,
                'prescription_id': obj.prescription.prescription_id,
                'date': obj.prescription.prescribed_date,
                'doctor_name': obj.prescription.doctor.full_name if obj.prescription.doctor else None,
                'diagnosis': obj.prescription.diagnosis,
                'total_medicines': len(obj.prescription.medicines) if obj.prescription.medicines else 0
            }
        return None

    def get_formatted_total(self, obj):
        return f"₹{float(obj.total_amount):.2f}"

    def get_formatted_date(self, obj):
        return obj.issue_date.strftime('%d %b %Y') if obj.issue_date else None


# Billing Create Serializer
class BillingCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating billing records"""

    class Meta:
        model = Billing
        fields = [
            'patient', 'appointment', 'prescription', 'doctor',
            'billing_type', 'amount', 'tax', 'discount', 'description',
            'due_date', 'items', 'metadata', 'notes'
        ]

    def validate(self, data):
        """Validate billing data"""
        # Ensure either appointment or prescription is provided
        if not data.get('appointment') and not data.get('prescription'):
            raise serializers.ValidationError(
                "Either appointment or prescription must be provided"
            )

        # Auto-set billing_type
        if not data.get('billing_type'):
            if data.get('appointment'):
                data['billing_type'] = 'appointment'
            elif data.get('prescription'):
                data['billing_type'] = 'prescription'

        # Calculate total amount
        amount = data.get('amount', 0)
        tax = data.get('tax', 0)
        discount = data.get('discount', 0)
        data['total_amount'] = amount + tax - discount

        return data

    def create(self, validated_data):
        """Create billing with auto-generated ID"""
        # Generate billing_id if not provided by client
        if 'billing_id' not in validated_data:
            validated_data['billing_id'] = f"BILL-{uuid.uuid4().hex[:8].upper()}"

        # Set issue date if not provided
        if 'issue_date' not in validated_data:
            validated_data['issue_date'] = timezone.now().date()

        # Set due date if not provided (30 days from issue date)
        if 'due_date' not in validated_data:
            validated_data['due_date'] = validated_data['issue_date'] + timedelta(days=30)

        return super().create(validated_data)


class HospitalFacilitySerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source='department.name', read_only=True)
    type = serializers.CharField(source='facility_type', read_only=True)

    class Meta:
        model = HospitalFacility
        fields = [
            'id', 'name', 'facility_type', 'type', 'department',
            'department_name', 'location', 'floor', 'room_number',
            'capacity', 'current_occupancy', 'status', 'equipment',
            'description', 'is_active', 'created_at', 'updated_at'
        ]
        read_only_fields = ('created_at', 'updated_at', 'current_occupancy')

    def validate(self, data):
        """Custom validation with debugging"""
        print("\n" + "=" * 40)
        print("SERIALIZER VALIDATION")
        print("=" * 40)
        print(f"Data being validated: {data}")

        # Check for required fields
        required_fields = ['name', 'facility_type', 'location']
        for field in required_fields:
            if field not in data or not data[field]:
                print(f"❌ Missing required field: {field}")

        # Check facility_type choices
        if 'facility_type' in data:
            valid_types = [choice[0] for choice in HospitalFacility.FACILITY_TYPES]
            if data['facility_type'] not in valid_types:
                print(f"❌ Invalid facility_type: {data['facility_type']}")
                print(f"❌ Valid choices: {valid_types}")

        # Check status choices
        if 'status' in data:
            valid_statuses = [choice[0] for choice in HospitalFacility.STATUS_CHOICES]
            if data['status'] not in valid_statuses:
                print(f"❌ Invalid status: {data['status']}")
                print(f"❌ Valid choices: {valid_statuses}")

        return data

    def create(self, validated_data):
        """Create with debugging"""
        print("\n" + "=" * 40)
        print("CREATING FACILITY")
        print("=" * 40)
        print(f"Validated data: {validated_data}")

        # Handle department - if it's empty string, set to None
        if 'department' in validated_data and validated_data['department'] == '':
            validated_data['department'] = None
            print("⚠️ Department set to None")

        # Ensure current_occupancy has a default value
        if 'current_occupancy' not in validated_data:
            validated_data['current_occupancy'] = 0
            print("⚠️ current_occupancy set to 0")

        try:
            facility = super().create(validated_data)
            print(f"✅ Facility created successfully: {facility.id}")
            return facility
        except Exception as e:
            print(f"❌ Error creating facility: {e}")
            raise


class ResourceSerializer(serializers.ModelSerializer):
    location_name = serializers.CharField(source='location.name', read_only=True)
    location_details = serializers.SerializerMethodField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    resource_type_display = serializers.CharField(source='get_resource_type_display', read_only=True)

    class Meta:
        model = Resource
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')

    def get_location_details(self, obj):
        if obj.location:
            return {
                'id': obj.location.id,
                'name': obj.location.name,
                'facility_type': obj.location.facility_type,
                'location': obj.location.location,
                'room_number': obj.location.room_number
            }
        return None


# In serializers.py
class StaffSerializer(serializers.ModelSerializer):
    department = DepartmentSerializer(read_only=True)
    department_id = serializers.IntegerField(write_only=True, required=False)
    user = UserSerializer(read_only=True)

    class Meta:
        model = Staff
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at')



class PharmacySerializer(serializers.ModelSerializer):
    class Meta:
        model = Pharmacy
        fields = [
            'id', 'name', 'location', 'phone', 'email',
            'in_charge', 'contact_person', 'opening_hours',
            'description', 'is_active', 'created_at', 'updated_at'
        ]
        read_only_fields = ('created_at', 'updated_at')


class PharmacistProfileSerializer(serializers.ModelSerializer):
    # User details
    user_id = serializers.IntegerField(source='user.id', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.EmailField(source='user.email', read_only=True)

    # Pharmacy details
    pharmacy_id = serializers.IntegerField(source='pharmacy.id', read_only=True)
    pharmacy_name = serializers.CharField(source='pharmacy.name', read_only=True)

    # Pharmacy field for input (use primary key)
    pharmacy = serializers.PrimaryKeyRelatedField(
        queryset=Pharmacy.objects.all(),
        required=False,
        allow_null=True
    )

    # User field for input (use primary key)
    user = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        required=True
    )

    class Meta:
        model = PharmacistProfile
        fields = [
            'id',
            'user', 'user_id', 'username', 'email',
            'full_name', 'license_number',
            'pharmacy', 'pharmacy_id', 'pharmacy_name',
            'experience', 'specialization', 'is_available',
            'contact_number', 'created_at'
        ]
        read_only_fields = [
            'user_id', 'username', 'email',
            'pharmacy_id', 'pharmacy_name', 'created_at'
        ]

    def to_representation(self, instance):
        """Custom representation to handle null pharmacy"""
        representation = super().to_representation(instance)

        # Handle null pharmacy
        if instance.pharmacy is None:
            representation['pharmacy_name'] = "No Pharmacy"
            representation['pharmacy_id'] = None

        # Ensure full_name is populated
        if not representation.get('full_name') and instance.user:
            representation['full_name'] = instance.user.get_full_name() or instance.user.username

        return representation

# ==================== SIMPLIFIED SERIALIZERS ====================
class SimplifiedBillingSerializer(serializers.ModelSerializer):
    """Simplified billing serializer for list views"""
    patient_name = serializers.CharField(source='patient.full_name', read_only=True)
    formatted_total = serializers.SerializerMethodField()
    formatted_date = serializers.SerializerMethodField()

    class Meta:
        model = Billing
        fields = [
            'id', 'billing_id', 'patient_name', 'billing_type',
            'total_amount', 'formatted_total', 'status', 'payment_method',
            'due_date', 'formatted_date', 'created_at'
        ]

    def get_formatted_total(self, obj):
        return f"₹{float(obj.total_amount):.2f}"

    def get_formatted_date(self, obj):
        return obj.due_date.strftime('%d %b %Y') if obj.due_date else None


# ==================== ADMIN SERIALIZERS ====================
class AdminUserSerializer(serializers.ModelSerializer):
    """Serializer for admin user management"""
    password = serializers.CharField(write_only=True, required=False, style={'input_type': 'password'})
    user_type = serializers.CharField(write_only=True, required=True)

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name',
                  'is_active', 'is_staff', 'is_superuser', 'password',
                  'user_type', 'date_joined', 'last_login']
        read_only_fields = ['date_joined', 'last_login']


class AdminDoctorProfileSerializer(serializers.ModelSerializer):
    """Admin serializer for doctor profiles"""
    user = serializers.PrimaryKeyRelatedField(queryset=User.objects.filter(groups__name='Doctor'))
    user_details = serializers.SerializerMethodField()
    full_name = serializers.CharField(read_only=True)  # Remove source parameter
    department_name = serializers.CharField(source='department.name', read_only=True, allow_null=True)

    class Meta:
        model = DoctorProfile
        fields = '__all__'
        read_only_fields = ['created_at', 'updated_at', 'full_name']

    def get_user_details(self, obj):
        if obj.user:
            return {
                'username': obj.user.username,
                'email': obj.user.email,
                'first_name': obj.user.first_name,
                'last_name': obj.user.last_name,
                'is_active': obj.user.is_active
            }
        return None

class AdminPatientProfileSerializer(serializers.ModelSerializer):
    """Admin serializer for patient profiles"""
    user = serializers.PrimaryKeyRelatedField(queryset=User.objects.filter(groups__name='Patient'))
    user_details = serializers.SerializerMethodField()

    class Meta:
        model = PatientProfile
        fields = '__all__'
        read_only_fields = ['patient_id', 'created_at', 'updated_at']

    def get_user_details(self, obj):
        return {
            'username': obj.user.username,
            'email': obj.user.email,
            'first_name': obj.user.first_name,
            'last_name': obj.user.last_name
        }


class AdminCreateUserSerializer(serializers.Serializer):
    """Serializer for creating users via admin with all profile details"""

    # User fields
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False)
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})
    first_name = serializers.CharField(required=False, max_length=30)
    last_name = serializers.CharField(required=False, max_length=150)
    user_type = serializers.ChoiceField(choices=[
        ('patient', 'Patient'),
        ('doctor', 'Doctor'),
        ('pharmacist', 'Pharmacist'),
        ('admin', 'Admin'),
        ('staff', 'Staff')
    ])
    is_staff = serializers.BooleanField(required=False, default=False)
    is_superuser = serializers.BooleanField(required=False, default=False)

    # ==================== PATIENT-SPECIFIC FIELDS ====================
    # Personal Information
    patient_full_name = serializers.CharField(required=False, max_length=100)
    date_of_birth = serializers.DateField(required=False)
    gender = serializers.ChoiceField(
        required=False,
        choices=[('Male', 'Male'), ('Female', 'Female'), ('Other', 'Other')]
    )
    blood_group = serializers.ChoiceField(
        required=False,
        choices=[
            ('A+', 'A+'), ('A-', 'A-'),
            ('B+', 'B+'), ('B-', 'B-'),
            ('AB+', 'AB+'), ('AB-', 'AB-'),
            ('O+', 'O+'), ('O-', 'O-'),
        ]
    )
    height = serializers.FloatField(required=False, help_text='Height in cm')
    weight = serializers.FloatField(required=False, help_text='Weight in kg')
    contact_number = serializers.CharField(required=False, max_length=15)

    # Emergency Contact
    emergency_contact_name = serializers.CharField(required=False, max_length=100)
    emergency_contact = serializers.CharField(required=False, max_length=15)
    address = serializers.CharField(required=False)

    # Medical Information
    allergies = serializers.CharField(required=False, default='')
    chronic_conditions = serializers.CharField(required=False, default='')

    # Insurance
    insurance_provider = serializers.CharField(required=False, max_length=200)
    insurance_policy_number = serializers.CharField(required=False, max_length=100)

    # ==================== DOCTOR-SPECIFIC FIELDS ====================
    # Professional Information
    specialization = serializers.ChoiceField(
        required=False,
        choices=[
            ('General Practitioner', 'General Practitioner'),
            ('Cardiology', 'Cardiology'),
            ('Dermatology', 'Dermatology'),
            ('Pediatrics', 'Pediatrics'),
            ('Orthopedics', 'Orthopedics'),
            ('Neurology', 'Neurology'),
            ('Gynecology', 'Gynecology'),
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
            ('Family Medicine', 'Family Medicine'),
            ('Physical Therapy', 'Physical Therapy'),
            ('Dentistry', 'Dentistry'),
            ('Ayurveda', 'Ayurveda'),
            ('Homeopathy', 'Homeopathy'),
            ('Other', 'Other'),
        ]
    )
    qualification = serializers.CharField(required=False, max_length=200)
    years_of_experience = serializers.IntegerField(required=False, default=0)
    consultation_fee = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        default=500.00
    )
    license_number = serializers.CharField(required=False, max_length=100)

    # Practice Details
    hospital = serializers.CharField(required=False, max_length=200)
    phone = serializers.CharField(required=False, max_length=20)
    doctor_address = serializers.CharField(required=False)
    bio = serializers.CharField(required=False)
    rating = serializers.DecimalField(
        max_digits=3,
        decimal_places=2,
        required=False,
        default=0.0
    )
    is_available = serializers.BooleanField(required=False, default=True)
    department_id = serializers.IntegerField(required=False)
    working_days = serializers.CharField(required=False, default='Monday-Friday')
    working_hours = serializers.CharField(
        required=False,
        default='9:00 AM - 5:00 PM'
    )

    # ==================== PHARMACIST-SPECIFIC FIELDS ====================
    pharmacist_full_name = serializers.CharField(required=False, max_length=100)
    pharmacist_license_number = serializers.CharField(required=False, max_length=100)
    pharmacy_id = serializers.IntegerField(required=False)
    pharmacist_experience = serializers.IntegerField(required=False, default=0)
    pharmacist_specialization = serializers.CharField(required=False, max_length=100)
    pharmacist_contact_number = serializers.CharField(required=False, max_length=15)

    # ==================== STAFF-SPECIFIC FIELDS ====================
    staff_type = serializers.ChoiceField(
        required=False,
        choices=[
            ('nurse', 'Nurse'),
            ('technician', 'Technician'),
            ('receptionist', 'Receptionist'),
            ('cleaner', 'Cleaner'),
            ('security', 'Security'),
            ('administrative', 'Administrative'),
            ('other', 'Other'),
        ]
    )
    staff_department_id = serializers.IntegerField(required=False)
    staff_qualification = serializers.CharField(required=False, max_length=200)
    staff_experience = serializers.IntegerField(required=False, default=0)
    date_of_joining = serializers.DateField(required=False)
    shift_timing = serializers.CharField(required=False, max_length=100)
    staff_emergency_contact = serializers.CharField(required=False, max_length=20)
    staff_address = serializers.CharField(required=False)

    def validate(self, data):
        """Validate based on user_type"""
        user_type = data.get('user_type')

        if user_type == 'patient':
            # Validate patient-specific fields if provided
            if 'height' in data and data['height'] is not None:
                if data['height'] <= 0:
                    raise serializers.ValidationError({"height": "Height must be positive"})

            if 'weight' in data and data['weight'] is not None:
                if data['weight'] <= 0:
                    raise serializers.ValidationError({"weight": "Weight must be positive"})

        elif user_type == 'doctor':
            if 'consultation_fee' in data and data['consultation_fee'] is not None:
                if data['consultation_fee'] < 0:
                    raise serializers.ValidationError({"consultation_fee": "Consultation fee cannot be negative"})

            if 'years_of_experience' in data and data['years_of_experience'] is not None:
                if data['years_of_experience'] < 0:
                    raise serializers.ValidationError({"years_of_experience": "Experience cannot be negative"})

        elif user_type == 'pharmacist':
            if 'pharmacy_id' in data:
                try:
                    Pharmacy.objects.get(id=data['pharmacy_id'])
                except Pharmacy.DoesNotExist:
                    raise serializers.ValidationError({"pharmacy_id": "Pharmacy does not exist"})

        elif user_type == 'staff':
            if 'staff_department_id' in data:
                try:
                    Department.objects.get(id=data['staff_department_id'])
                except Department.DoesNotExist:
                    raise serializers.ValidationError({"staff_department_id": "Department does not exist"})

        return data

    def create(self, validated_data):
        """Create user with appropriate profile based on user_type"""
        from django.contrib.auth.models import Group
        from django.db import transaction

        user_type = validated_data.pop('user_type')

        # Extract user data
        user_data = {
            'username': validated_data.pop('username'),
            'email': validated_data.pop('email', ''),
            'password': validated_data.pop('password'),
            'first_name': validated_data.pop('first_name', ''),
            'last_name': validated_data.pop('last_name', ''),
            'is_staff': validated_data.pop('is_staff', False),
            'is_superuser': validated_data.pop('is_superuser', False),
        }

        with transaction.atomic():
            # Create user
            user = User.objects.create_user(
                username=user_data['username'],
                email=user_data['email'],
                password=user_data['password'],
                first_name=user_data['first_name'],
                last_name=user_data['last_name'],
                is_staff=user_data['is_staff'],
                is_superuser=user_data['is_superuser']
            )

            # Assign to appropriate group
            group, _ = Group.objects.get_or_create(name=user_type.capitalize())
            user.groups.add(group)

            # Create specific profile based on user_type
            if user_type == 'patient':
                self.create_patient_profile(user, validated_data)
            elif user_type == 'doctor':
                self.create_doctor_profile(user, validated_data)
            elif user_type == 'pharmacist':
                self.create_pharmacist_profile(user, validated_data)
            elif user_type == 'staff':
                self.create_staff_profile(user, validated_data)
            elif user_type == 'admin':
                # For admin, just add to Admin group and set staff permissions
                user.is_staff = True
                user.is_superuser = True
                user.save()

            return user

    def create_patient_profile(self, user, data):
        """Create patient profile with all details"""
        # Get department if specified (though patients usually don't have departments)
        department_id = data.pop('department_id', None)
        department = None
        if department_id:
            try:
                department = Department.objects.get(id=department_id)
            except Department.DoesNotExist:
                pass

        # Prepare patient data
        patient_data = {
            'user': user,
            'full_name': data.pop('patient_full_name',
                                  '') or f"{user.first_name} {user.last_name}".strip() or user.username,
            'date_of_birth': data.pop('date_of_birth', None),
            'gender': data.pop('gender', 'Other'),
            'blood_group': data.pop('blood_group', None),
            'height': data.pop('height', None),
            'weight': data.pop('weight', None),
            'contact_number': data.pop('contact_number', None),
            'emergency_contact_name': data.pop('emergency_contact_name', None),
            'emergency_contact': data.pop('emergency_contact', None),
            'address': data.pop('address', None),
            'allergies': data.pop('allergies', ''),
            'chronic_conditions': data.pop('chronic_conditions', ''),
            'insurance_provider': data.pop('insurance_provider', None),
            'insurance_policy_number': data.pop('insurance_policy_number', None),
        }

        # Create patient profile
        PatientProfile.objects.create(**patient_data)

    def create_doctor_profile(self, user, data):
        """Create doctor profile with all details"""
        # Get department if specified
        department_id = data.pop('department_id', None)
        department = None
        if department_id:
            try:
                department = Department.objects.get(id=department_id)
            except Department.DoesNotExist:
                pass

        # Prepare doctor data
        doctor_data = {
            'user': user,
            'specialization': data.pop('specialization', 'General Practitioner'),
            'qualification': data.pop('qualification', 'MBBS'),
            'years_of_experience': data.pop('years_of_experience', 0),
            'consultation_fee': data.pop('consultation_fee', 500.00),
            'license_number': data.pop('license_number', f"DR-{uuid.uuid4().hex[:8].upper()}"),
            'hospital': data.pop('hospital', ''),
            'phone': data.pop('phone', ''),
            'address': data.pop('doctor_address', ''),
            'bio': data.pop('bio', 'Bio not yet added'),
            'rating': data.pop('rating', 0.0),
            'is_available': data.pop('is_available', True),
            'department': department,
            'working_days': data.pop('working_days', 'Monday-Friday'),
            'working_hours': data.pop('working_hours', '9:00 AM - 5:00 PM'),
        }

        # Create doctor profile
        DoctorProfile.objects.create(**doctor_data)

    def create_pharmacist_profile(self, user, data):
        """Create pharmacist profile with all details"""
        # Get pharmacy
        pharmacy_id = data.pop('pharmacy_id')
        pharmacy = None
        if pharmacy_id:
            try:
                pharmacy = Pharmacy.objects.get(id=pharmacy_id)
            except Pharmacy.DoesNotExist:
                # Create a default pharmacy if not found
                pharmacy = Pharmacy.objects.create(
                    name="Hospital Pharmacy",
                    location="Main Building, Ground Floor",
                    phone="+91-XXXXXXXXXX",
                    email="pharmacy@hospital.com",
                    is_active=True
                )

        # Prepare pharmacist data
        pharmacist_data = {
            'user': user,
            'full_name': data.pop('pharmacist_full_name',
                                  '') or f"{user.first_name} {user.last_name}".strip() or user.username,
            'license_number': data.pop('pharmacist_license_number', f"PHARM-{uuid.uuid4().hex[:8].upper()}"),
            'pharmacy': pharmacy,
            'experience': data.pop('pharmacist_experience', 0),
            'specialization': data.pop('pharmacist_specialization', 'General Pharmacy'),
            'is_available': True,
            'contact_number': data.pop('pharmacist_contact_number', ''),
        }

        # Create pharmacist profile
        PharmacistProfile.objects.create(**pharmacist_data)

    def create_staff_profile(self, user, data):
        """Create staff profile with all details"""
        # Get department
        department_id = data.pop('staff_department_id', None)
        department = None
        if department_id:
            try:
                department = Department.objects.get(id=department_id)
            except Department.DoesNotExist:
                pass

        # Prepare staff data
        staff_data = {
            'user': user,
            'staff_type': data.pop('staff_type', 'other'),
            'department': department,
            'qualification': data.pop('staff_qualification', ''),
            'experience': data.pop('staff_experience', 0),
            'date_of_joining': data.pop('date_of_joining', timezone.now().date()),
            'shift_timing': data.pop('shift_timing', ''),
            'emergency_contact': data.pop('staff_emergency_contact', ''),
            'address': data.pop('staff_address', ''),
            'is_active': True,
        }

        # Create staff profile
        Staff.objects.create(**staff_data)

class AdminBulkUserActionsSerializer(serializers.Serializer):
    """Serializer for bulk user actions"""
    user_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=True
    )
    action = serializers.ChoiceField(
        choices=['activate', 'deactivate', 'delete'],
        required=True
    )

    def validate_user_ids(self, value):
        if not value:
            raise serializers.ValidationError("user_ids cannot be empty")
        return value


class AdminSearchSerializer(serializers.Serializer):
    """Serializer for admin search results"""
    users = UserSerializer(many=True, required=False)
    doctors = DoctorProfileSerializer(many=True, required=False)
    patients = PatientProfileSerializer(many=True, required=False)
    appointments = AppointmentSerializer(many=True, required=False)
    prescriptions = PrescriptionSerializer(many=True, required=False)

    def to_representation(self, instance):
        return instance


class AdminAnalyticsSerializer(serializers.Serializer):
    """Serializer for admin analytics"""

    class DailyStatSerializer(serializers.Serializer):
        date = serializers.CharField()
        count = serializers.IntegerField()
        revenue = serializers.FloatField(required=False)

    class StatSerializer(serializers.Serializer):
        total = serializers.IntegerField()
        new_today = serializers.IntegerField(required=False)
        new_month = serializers.IntegerField(required=False)
        available = serializers.IntegerField(required=False)
        unavailable = serializers.IntegerField(required=False)
        today = serializers.IntegerField(required=False)
        completed = serializers.IntegerField(required=False)
        pending = serializers.IntegerField(required=False)
        monthly = serializers.FloatField(required=False)
        average_daily = serializers.FloatField(required=False)
        active = serializers.IntegerField(required=False)
        sent_to_pharmacy = serializers.IntegerField(required=False)

    class DoctorPerformanceSerializer(serializers.Serializer):
        id = serializers.IntegerField()
        name = serializers.CharField()
        specialization = serializers.CharField()
        total_appointments = serializers.IntegerField()
        completed_appointments = serializers.IntegerField()
        rating = serializers.FloatField()

    class RecentActivitySerializer(serializers.Serializer):
        id = serializers.IntegerField()
        username = serializers.CharField(required=False)
        email = serializers.EmailField(required=False)
        date_joined = serializers.DateTimeField(required=False)
        appointment_id = serializers.CharField(required=False)
        patient_name = serializers.CharField(required=False)
        doctor_name = serializers.CharField(required=False)
        appointment_date = serializers.DateField(required=False)
        status = serializers.CharField(required=False)
        billing_id = serializers.CharField(required=False)
        total_amount = serializers.FloatField(required=False)
        payment_method = serializers.CharField(required=False)
        paid_date = serializers.DateField(required=False)

    stats = serializers.DictField(child=StatSerializer())
    trends = serializers.DictField(child=DailyStatSerializer(many=True))
    performance = serializers.DictField()
    recent_activity = serializers.DictField()


# ==================== IMPORT ALIASES FOR BACKWARD COMPATIBILITY ====================

# Create aliases for compatibility with old code
PatientSerializer = PatientProfileSerializer
PatientCompactSerializer = PatientProfileCompactSerializer
DoctorSerializer = DoctorProfileSerializer

# Now these aliases will work since all classes are defined
AppointmentSerializerLegacy = AppointmentLegacySerializer
MedicalRecordSerializerLegacy = MedicalRecordLegacySerializer
PrescriptionSerializerLegacy = PrescriptionLegacySerializer
BillingSerializerLegacy = BillingLegacySerializer