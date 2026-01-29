
from django.contrib.auth import authenticate
from rest_framework import viewsets, generics, status, permissions, filters
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, AllowAny, IsAdminUser
from django.contrib.auth.models import User, Group
from django.shortcuts import get_object_or_404
from django.db.models import Count, Sum, Q, F
from django.utils import timezone
from django.http import Http404
from django_filters.rest_framework import DjangoFilterBackend

from django.db import transaction
from datetime import date, timedelta, datetime
import uuid
import logging
import traceback
import json

from django.http import JsonResponse
from django.urls import path, include



from decimal import Decimal

# Stripe imports
import stripe
from django.conf import settings



# JWT imports
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.authentication import JWTAuthentication

# Model imports
from .models import (
    Department, Appointment, MedicalRecord, Prescription,
    Billing, HealthEducation, DoctorProfile, PatientProfile,
    Pharmacy, Medicine, PharmacistProfile,
    HospitalFacility, Resource, Staff
)

# Serializer imports
from .serializers import (
    UserSerializer, UserCreateSerializer, DoctorProfileLiteSerializer,
    PatientProfileSerializer, DoctorProfileSerializer,
    AppointmentSerializer, MedicalRecordSerializer,
    PrescriptionSerializer,PharmacistProfileSerializer,
    DepartmentSerializer, HealthEducationSerializer,
    PharmacySerializer, MedicineSerializer,
    PrescriptionCreateSerializer, PrescriptionUpdateSerializer,
    BillingCreateSerializer,
    BillingSerializer, HospitalFacilitySerializer,
    ResourceSerializer,
    StaffSerializer, PharmacistProfileSerializer,
    SimplifiedBillingSerializer,AdminCreateUserSerializer
)

# Import permissions
from .permissions import IsDoctor, IsPatient, IsPharmacist, IsAdmin

# Configure Stripe
stripe.api_key = settings.STRIPE_SECRET_KEY

logger = logging.getLogger(__name__)


# =========================================================
# UTILITY FUNCTIONS
# =========================================================

class DecimalJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)
        return super().default(obj)


# Update the ensure_medicines_list function at the top of views.py:
def ensure_medicines_list(medicines):
    """Ensure medicines is always a list"""
    if medicines is None:
        return []

    # If it's already a list, return it
    if isinstance(medicines, list):
        return medicines

    # Try to parse JSON string
    if isinstance(medicines, str):
        try:
            # Remove any extra quotes
            cleaned = medicines.strip()
            if cleaned.startswith('"') and cleaned.endswith('"'):
                cleaned = cleaned[1:-1]

            # Try to parse as JSON
            try:
                parsed = json.loads(cleaned)
                if isinstance(parsed, list):
                    return parsed
                elif isinstance(parsed, dict):
                    return [parsed]
                else:
                    return [{"medicine_name": str(parsed)}]
            except json.JSONDecodeError:
                # If it's not valid JSON, check if it looks like a Python list
                if cleaned.startswith('[') and cleaned.endswith(']'):
                    # Try to safely evaluate it
                    try:
                        # Use ast.literal_eval for safe evaluation
                        import ast
                        parsed = ast.literal_eval(cleaned)
                        if isinstance(parsed, list):
                            return parsed
                    except:
                        pass

                # If all else fails, treat it as a string medicine
                return [{"medicine_name": cleaned}]
        except Exception as e:
            print(f"Error parsing medicines string: {e}")
            return [{"medicine_name": medicines}]

    # If it's a dict (single medicine), wrap it in a list
    if isinstance(medicines, dict):
        return [medicines]

    # If it's any other type, try to convert it
    try:
        return list(medicines)
    except:
        return []


# =========================================================
# NEW BILLING API ENDPOINTS
# =========================================================

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_prescription_bill(prescription):
    """Create a billing record for a prescription"""
    try:
        print(f"🔄 Creating bill for prescription {prescription.id}")

        # Check if bill already exists
        existing_bill = Billing.objects.filter(
            prescription=prescription,
            billing_type='prescription'
        ).first()

        if existing_bill:
            print(f"✅ Bill already exists: {existing_bill.billing_id}")
            return existing_bill

        # Calculate total amount
        total_amount = Decimal('0.00')
        medicines_list = ensure_medicines_list(prescription.medicines)

        for medicine in medicines_list:
            if isinstance(medicine, dict):
                # Try different possible keys for price
                price_keys = ['total_price', 'totalAmount', 'price', 'amount']
                for key in price_keys:
                    if key in medicine and medicine[key]:
                        try:
                            price = Decimal(str(medicine[key]))
                            total_amount += price
                            break
                        except:
                            continue

        # Use prescription total_amount if calculated amount is zero
        if total_amount == Decimal('0.00'):
            total_amount = prescription.total_amount or Decimal('500.00')

        # Ensure total_amount is a Decimal
        if not isinstance(total_amount, Decimal):
            total_amount = Decimal(str(total_amount))

        print(f"💰 Calculated total amount: {total_amount}")

        # Create billing record
        billing = Billing.objects.create(
            patient=prescription.patient,
            prescription=prescription,
            doctor=prescription.doctor,
            billing_type='prescription',
            amount=total_amount,
            tax=Decimal('0.00'),
            discount=Decimal('0.00'),
            total_amount=total_amount,
            status='pending',
            description=f"Prescription #{prescription.prescription_id} - {prescription.diagnosis or 'Medicines'}",
            issue_date=timezone.now().date(),
            due_date=prescription.valid_until or (timezone.now().date() + timedelta(days=30)),
            items=medicines_list,
            notes=f"Prescribed by Dr. {prescription.doctor.full_name if prescription.doctor else 'Unknown'}"
        )

        print(f"✅ Created bill {billing.billing_id} for prescription {prescription.id}")
        return billing

    except Exception as e:
        print(f"❌ Failed to create bill for prescription {prescription.id}: {str(e)}")
        import traceback
        traceback.print_exc()
        return None


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def generate_missing_prescription_bills(request):
    """Generate bills for prescriptions without existing bills"""
    try:
        user = request.user

        # Check if user is admin or doctor
        if not (user.is_staff or user.groups.filter(name__in=['Admin', 'Doctor']).exists()):
            return Response({'error': 'Unauthorized'}, status=403)

        # Get all prescriptions without bills
        prescriptions_without_bills = Prescription.objects.filter(
            total_amount__gt=0
        ).exclude(
            id__in=Billing.objects.filter(prescription__isnull=False).values('prescription_id')
        )

        created_bills = []

        for prescription in prescriptions_without_bills:
            try:
                billing = create_prescription_bill(prescription)
                if billing:
                    created_bills.append({
                        'prescription_id': prescription.id,
                        'prescription_code': prescription.prescription_id,
                        'billing_id': billing.billing_id,
                        'amount': float(billing.total_amount)
                    })
                    print(f"✅ Created bill for prescription {prescription.prescription_id}")
            except Exception as e:
                print(f"❌ Failed to create bill for prescription {prescription.id}: {str(e)}")
                continue

        return Response({
            'success': True,
            'message': f'Created {len(created_bills)} missing prescription bills',
            'created_bills': created_bills,
            'total_prescriptions_without_bills': prescriptions_without_bills.count()
        }, status=200)

    except Exception as e:
        print(f"❌ Error generating missing prescription bills: {str(e)}")
        return Response({
            'success': False,
            'error': str(e)
        }, status=500)
# =========================================================
# AUTH VIEWS
# =========================================================

class AuthViewSet(viewsets.ViewSet):
    """Authentication endpoints"""
    permission_classes = [permissions.AllowAny]

    @action(detail=False, methods=['post'])
    def register(self, request):
        """Register a new user"""
        try:
            data = request.data
            username = data.get('username')
            password = data.get('password')
            email = data.get('email')
            first_name = data.get('first_name', '')
            last_name = data.get('last_name', '')
            user_type = data.get('user_type', 'patient')

            # Validation
            if not username or not password:
                return Response(
                    {'error': 'Username and password are required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Check if user exists
            if User.objects.filter(username=username).exists():
                return Response(
                    {'error': 'Username already exists'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if email and User.objects.filter(email=email).exists():
                return Response(
                    {'error': 'Email already registered'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Create user
            user = User.objects.create_user(
                username=username,
                password=password,
                email=email,
                first_name=first_name,
                last_name=last_name
            )

            # Assign user to appropriate group
            if user_type == 'doctor':
                group_name = 'Doctor'
            elif user_type == 'admin':
                group_name = 'Admin'
            elif user_type == 'pharmacist':
                group_name = 'Pharmacist'
            elif user_type == 'staff':
                group_name = 'Staff'
            else:
                group_name = 'Patient'

            try:
                group = Group.objects.get(name=group_name)
                user.groups.add(group)
            except Group.DoesNotExist:
                group = Group.objects.create(name=group_name)
                user.groups.add(group)

            # Create appropriate profile
            if user_type == 'patient':
                try:
                    patient = PatientProfile.objects.create(
                        user=user,
                        full_name=f"{first_name} {last_name}".strip(),
                        date_of_birth=data.get('date_of_birth', None),
                        gender=data.get('gender', 'Other'),
                        blood_group=data.get('blood_group', ''),
                        height=data.get('height', None),
                        weight=data.get('weight', None),
                        contact_number=data.get('contact_number', ''),
                        emergency_contact_name=data.get('emergency_contact_name', ''),
                        emergency_contact=data.get('emergency_contact', ''),
                        address=data.get('address', ''),
                        allergies=data.get('allergies', ''),
                        chronic_conditions=data.get('chronic_conditions', ''),
                        insurance_provider=data.get('insurance_provider', ''),
                        insurance_policy_number=data.get('insurance_policy_number', '')
                    )
                    logger.info(f"PatientProfile created for user {user.username}")
                except Exception as e:
                    logger.error(f"Error creating patient profile: {str(e)}")

            elif user_type == 'doctor':
                try:
                    doctor = DoctorProfile.objects.create(
                        user=user,
                        full_name=f"{first_name} {last_name}".strip(),
                        specialization=data.get('specialization', 'General Practitioner'),
                        qualification=data.get('qualification', ''),
                        experience=data.get('experience', 0),
                        license_number=data.get('license_number', f"DOC-{user.id}-{date.today().year}"),
                        consultation_fee=data.get('consultation_fee', 500.00),
                        bio=data.get('bio', 'Bio not yet added'),
                        is_available=True,
                        working_days=data.get('working_days', 'Monday-Friday'),
                        working_hours=data.get('working_hours', '9:00 AM - 5:00 PM'),
                        rating=data.get('rating', 0.0)
                    )
                    logger.info(f"DoctorProfile created for user {user.username}")
                except Exception as e:
                    logger.error(f"Error creating doctor profile: {str(e)}")

            elif user_type == 'pharmacist':
                try:
                    pharmacy = Pharmacy.objects.filter(is_active=True).first()
                    if not pharmacy:
                        pharmacy = Pharmacy.objects.create(
                            name="Hospital Pharmacy",
                            location="Main Building, Ground Floor",
                            phone="+91-XXXXXXXXXX",
                            email="pharmacy@hospital.com",
                            is_active=True
                        )

                    pharmacist = PharmacistProfile.objects.create(
                        user=user,
                        full_name=f"{first_name} {last_name}".strip(),
                        pharmacy=pharmacy,
                        experience=data.get('experience', 0),
                        specialization=data.get('specialization', ''),
                        contact_number=data.get('contact_number', '')
                    )
                    logger.info(f"PharmacistProfile created for user {user.username}")
                except Exception as e:
                    logger.error(f"Error creating pharmacist profile: {str(e)}")

            elif user_type == 'admin':
                user.is_staff = True
                user.is_superuser = True
                user.save()

            # Generate tokens
            refresh = RefreshToken.for_user(user)

            return Response({
                'message': 'Registration successful',
                'user_type': user_type,
                'user_id': user.id,
                'username': user.username,
                'first_name': user.first_name,
                'last_name': user.last_name,
                'full_name': f"{first_name} {last_name}".strip(),
                'access_token': str(refresh.access_token),
                'refresh_token': str(refresh)
            }, status=status.HTTP_201_CREATED)

        except Exception as e:
            logger.error(f"Registration error: {str(e)}")
            return Response(
                {'error': f'Registration failed: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['post'])
    def login(self, request):
        """Login user"""
        try:
            username = request.data.get('username')
            password = request.data.get('password')

            if not username or not password:
                return Response(
                    {'error': 'Username and password are required'},
                    status=400
                )

            user = authenticate(username=username, password=password)

            if user is None:
                return Response(
                    {'error': 'Invalid username or password'},
                    status=401
                )

            if not user.is_active:
                return Response(
                    {'error': 'Account is disabled'},
                    status=401
                )

            refresh = RefreshToken.for_user(user)

            if user.is_superuser or user.groups.filter(name='Admin').exists():
                user_type = 'admin'
            elif user.groups.filter(name='Doctor').exists():
                user_type = 'doctor'
            elif user.groups.filter(name='Pharmacist').exists():
                user_type = 'pharmacist'
            elif user.groups.filter(name='Staff').exists():
                user_type = 'staff'
            elif user.groups.filter(name='Patient').exists():
                user_type = 'patient'
            else:
                user_type = 'patient'

            return Response({
                'message': 'Login successful',
                'user_type': user_type,
                'user_id': user.id,
                'username': user.username,
                'first_name': user.first_name,
                'last_name': user.last_name,
                'full_name': f"{user.first_name} {user.last_name}".strip(),
                'access_token': str(refresh.access_token),
                'refresh_token': str(refresh)
            })

        except Exception as e:
            logger.error(f"Login error: {str(e)}")
            return Response({'error': str(e)}, status=500)


# =========================================================
# DASHBOARD VIEWS
# =========================================================

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_dashboard_stats(request):
    """Admin dashboard statistics"""
    if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
        return Response({'error': 'Unauthorized'}, status=403)

    today = date.today()
    doctors = DoctorProfile.objects.all()
    patients = PatientProfile.objects.all()
    appointments = Appointment.objects.all()
    bills = Billing.objects.all()

    paid_bills = bills.filter(status='paid')
    total_revenue = sum([float(bill.total_amount) for bill in paid_bills])

    return Response({
        'stats': {
            'total_users': User.objects.count(),
            'total_patients': patients.count(),
            'total_doctors': doctors.count(),
            'active_doctors': doctors.filter(is_available=True).count(),
            'total_appointments': appointments.count(),
            'today_appointments': appointments.filter(appointment_date=today).count(),
            'completed_appointments': appointments.filter(status='Completed').count(),
            'pending_appointments': appointments.filter(status='Scheduled').count(),
            'total_bills': bills.count(),
            'paid_bills': paid_bills.count(),
            'pending_bills': bills.filter(status='pending').count(),
            'total_revenue': total_revenue,
            'monthly_revenue': total_revenue,
            'recent_appointments': appointments.filter(appointment_date__gte=today - timedelta(days=7)).count()
        }
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def patient_dashboard_stats(request):
    """Patient dashboard statistics"""
    try:
        patient = get_object_or_404(PatientProfile, user=request.user)
        today = date.today()

        appointments = Appointment.objects.filter(patient=patient)
        medical_records = MedicalRecord.objects.filter(patient=patient)
        prescriptions = Prescription.objects.filter(patient=patient)
        bills = Billing.objects.filter(patient=patient)

        return Response({
            'stats': {
                'total_appointments': appointments.count(),
                'upcoming_appointments': appointments.filter(
                    appointment_date__gte=today,
                    status__in=['Scheduled', 'Confirmed']
                ).count(),
                'medical_records': medical_records.count(),
                'active_prescriptions': prescriptions.filter(status__in=['active', 'sent_to_pharmacy']).count(),
                'pending_bills': bills.filter(status='pending').count(),
                'total_bills': bills.count(),
                'paid_bills': bills.filter(status='paid').count(),
                'completed_appointments': appointments.filter(status='Completed').count(),
                'cancelled_appointments': appointments.filter(status='Cancelled').count()
            }
        })
    except Exception as e:
        logger.error(f"Error in patient_dashboard_stats: {str(e)}")
        return Response({
            'stats': {
                'total_appointments': 0,
                'upcoming_appointments': 0,
                'medical_records': 0,
                'active_prescriptions': 0,
                'pending_bills': 0,
                'total_bills': 0,
                'paid_bills': 0,
                'completed_appointments': 0,
                'cancelled_appointments': 0
            }
        }, status=200)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def doctor_dashboard_stats(request):
    """Doctor dashboard statistics"""
    try:
        doctor = get_object_or_404(DoctorProfile, user=request.user)
        today = date.today()
        start_of_month = today.replace(day=1)

        appointments = Appointment.objects.filter(doctor=doctor)
        patient_ids = appointments.values_list('patient', flat=True).distinct()

        monthly_appointments = appointments.filter(
            appointment_date__gte=start_of_month,
            appointment_date__lte=today,
            status='Completed'
        )
        monthly_earnings = sum([float(appointment.doctor.consultation_fee) for appointment in monthly_appointments])

        total_reviews = 10
        positive_reviews = 8
        patient_satisfaction = (positive_reviews / total_reviews * 100) if total_reviews > 0 else 0

        return Response({
            'stats': {
                'total_appointments': appointments.count(),
                'today_appointments': appointments.filter(
                    appointment_date=today,
                    status__in=['Scheduled', 'Confirmed']
                ).count(),
                'total_patients': PatientProfile.objects.filter(id__in=patient_ids).count(),
                'completed_appointments': appointments.filter(status='Completed').count(),
                'pending_prescriptions': Prescription.objects.filter(doctor=doctor).count(),
                'monthly_earnings': monthly_earnings,
                'patient_satisfaction': round(patient_satisfaction, 1),
                'upcoming_slots': 8,
                'new_patients_this_month': PatientProfile.objects.filter(
                    id__in=patient_ids,
                    created_at__gte=start_of_month
                ).count()
            }
        })
    except Exception as e:
        logger.error(f"Error in doctor_dashboard_stats: {str(e)}")
        return Response({
            'stats': {
                'total_appointments': 0,
                'today_appointments': 0,
                'total_patients': 0,
                'completed_appointments': 0,
                'pending_prescriptions': 0,
                'monthly_earnings': 0,
                'patient_satisfaction': 0,
                'upcoming_slots': 0,
                'new_patients_this_month': 0
            }
        }, status=200)


# =========================================================
# USER DATA VIEWS
# =========================================================

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_user_data(request):
    """Get authenticated user data"""
    user = request.user

    if user.is_superuser or user.groups.filter(name='Admin').exists():
        user_type = 'admin'
    elif user.groups.filter(name='Doctor').exists():
        user_type = 'doctor'
    elif user.groups.filter(name='Pharmacist').exists():
        user_type = 'pharmacist'
    elif user.groups.filter(name='Staff').exists():
        user_type = 'staff'
    elif user.groups.filter(name='Patient').exists():
        user_type = 'patient'
    else:
        user_type = 'patient'

    data = {
        'id': user.id,
        'username': user.username,
        'email': user.email,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'full_name': f"{user.first_name} {user.last_name}".strip(),
        'user_type': user_type,
        'groups': list(user.groups.values_list('name', flat=True))
    }

    if user_type == 'patient':
        try:
            patient = PatientProfile.objects.get(user=user)
            data['profile'] = {
                'id': patient.id,
                'full_name': patient.full_name,
                'date_of_birth': patient.date_of_birth,
                'gender': patient.gender,
                'blood_group': patient.blood_group,
                'height': patient.height,
                'weight': patient.weight,
                'contact_number': patient.contact_number,
                'emergency_contact': patient.emergency_contact,
                'emergency_contact_name': patient.emergency_contact_name,
                'address': patient.address,
                'allergies': patient.allergies,
                'chronic_conditions': patient.chronic_conditions,
                'insurance_provider': patient.insurance_provider,
                'insurance_policy_number': patient.insurance_policy_number,
                'patient_id': patient.patient_id,
                'age': patient.age,
                'bmi': patient.bmi
            }
        except PatientProfile.DoesNotExist:
            data['profile'] = None

    elif user_type == 'doctor':
        try:
            doctor = DoctorProfile.objects.get(user=user)
            data['profile'] = {
                'id': doctor.id,
                'full_name': doctor.full_name,
                'specialization': doctor.specialization,
                'license_number': doctor.license_number,
                'consultation_fee': float(doctor.consultation_fee),
                'is_available': doctor.is_available,
                'working_days': doctor.working_days,
                'working_hours': doctor.working_hours,
                'qualification': doctor.qualification,
                'bio': doctor.bio,
                'experience': doctor.experience,
                'rating': float(doctor.rating),
                'department': doctor.department.name if doctor.department else None
            }
        except DoctorProfile.DoesNotExist:
            data['profile'] = None

    elif user_type == 'pharmacist':
        try:
            pharmacist = PharmacistProfile.objects.get(user=user)
            data['profile'] = {
                'id': pharmacist.id,
                'full_name': pharmacist.full_name,
                'license_number': pharmacist.license_number,
                'pharmacy_id': pharmacist.pharmacy.id,
                'pharmacy_name': pharmacist.pharmacy.name,
                'pharmacy_location': pharmacist.pharmacy.location,
                'pharmacy_phone': pharmacist.pharmacy.phone,
                'experience': pharmacist.experience,
                'specialization': pharmacist.specialization,
                'is_available': pharmacist.is_available,
                'contact_number': pharmacist.contact_number,
                'created_at': pharmacist.created_at
            }
        except PharmacistProfile.DoesNotExist:
            data['profile'] = None

    return Response(data)


# =========================================================
# DOCTOR VIEWS
# =========================================================

class DoctorProfileView(APIView):
    """Doctor profile view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get doctor profile"""
        try:
            doctor = get_object_or_404(DoctorProfile, user=request.user)
            return Response({
                'id': doctor.id,
                'full_name': doctor.full_name,
                'specialization': doctor.specialization,
                'license_number': doctor.license_number,
                'consultation_fee': float(doctor.consultation_fee),
                'is_available': doctor.is_available,
                'working_days': doctor.working_days,
                'working_hours': doctor.working_hours,
                'qualification': doctor.qualification,
                'bio': doctor.bio,
                'experience': doctor.experience,
                'rating': float(doctor.rating),
                'department': doctor.department.name if doctor.department else None
            })
        except Exception as e:
            logger.error(f"Error in DoctorProfileView: {str(e)}")
            return Response({
                'id': request.user.id,
                'full_name': f"{request.user.first_name} {request.user.last_name}".strip(),
                'specialization': 'General Practitioner',
                'consultation_fee': 500.00,
                'is_available': True
            })


class DoctorAppointmentsView(APIView):
    """Doctor appointments view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get doctor appointments"""
        try:
            doctor = get_object_or_404(DoctorProfile, user=request.user)
            status_filter = request.GET.get('status', None)
            date_filter = request.GET.get('date', None)

            appointments = Appointment.objects.filter(doctor=doctor).exclude(status='Cancelled')

            if status_filter:
                appointments = appointments.filter(status=status_filter)

            if date_filter:
                appointments = appointments.filter(appointment_date=date_filter)

            appointments = appointments.order_by('appointment_date', 'appointment_time')

            appointments_data = []
            for appointment in appointments:
                appointments_data.append({
                    'id': appointment.id,
                    'patient_id': appointment.patient.id if appointment.patient else None,
                    'patient_name': appointment.patient.full_name if appointment.patient else 'Unknown',
                    'patient_age': appointment.patient.age if appointment.patient else None,
                    'patient_gender': appointment.patient.gender if appointment.patient else None,
                    'appointment_date': appointment.appointment_date,
                    'appointment_time': appointment.appointment_time.strftime(
                        '%H:%M') if appointment.appointment_time else '00:00',
                    'reason': appointment.reason,
                    'symptoms': appointment.symptoms,
                    'status': appointment.status,
                    'duration': appointment.duration,
                    'created_at': appointment.created_at,
                    'consultation_fee': float(appointment.doctor.consultation_fee) if appointment.doctor else 0,
                    'notes': appointment.notes
                })

            return Response(appointments_data)
        except Exception as e:
            logger.error(f"Error getting doctor appointments: {str(e)}")
            return Response([], status=200)


class DoctorPatientsView(APIView):
    """Doctor patients view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get doctor's patients"""
        try:
            doctor = get_object_or_404(DoctorProfile, user=request.user)

            patient_ids = Appointment.objects.filter(
                doctor=doctor
            ).values_list('patient', flat=True).distinct()

            patients = PatientProfile.objects.filter(id__in=patient_ids)

            if not patients.exists():
                patients = PatientProfile.objects.all()[:20]

            patients_data = []
            for patient in patients:
                last_appointment = Appointment.objects.filter(
                    doctor=doctor,
                    patient=patient
                ).order_by('-appointment_date').first()

                patients_data.append({
                    'id': patient.id,
                    'patient_id': patient.patient_id,
                    'full_name': patient.full_name or f"{patient.user.first_name} {patient.user.last_name}",
                    'age': patient.age,
                    'gender': patient.gender,
                    'blood_group': patient.blood_group,
                    'contact_number': patient.contact_number,
                    'email': patient.user.email if patient.user else None,
                    'last_visit': last_appointment.appointment_date if last_appointment else None,
                    'active_prescriptions': Prescription.objects.filter(patient=patient).count(),
                })

            return Response(patients_data)
        except Exception as e:
            logger.error(f"Error in DoctorPatientsView: {str(e)}")
            return Response([], status=200)


class DoctorPatientDetailView(APIView):
    """Doctor patient detail view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, patient_id):
        """Get patient details for doctor"""
        try:
            doctor = get_object_or_404(DoctorProfile, user=request.user)

            try:
                patient_id_int = int(patient_id)
                patient = get_object_or_404(PatientProfile, id=patient_id_int)
            except ValueError:
                patient = get_object_or_404(PatientProfile, patient_id=patient_id)

            # Get appointments with this doctor
            appointments_with_doctor = Appointment.objects.filter(
                doctor=doctor,
                patient=patient
            ).order_by('-appointment_date')

            # Get all appointments
            all_appointments = Appointment.objects.filter(
                patient=patient
            ).order_by('-appointment_date')

            # Get medical records
            medical_records = MedicalRecord.objects.filter(
                patient=patient
            ).order_by('-date')[:10]

            # Get prescriptions from this doctor
            prescriptions = Prescription.objects.filter(
                patient=patient,
                doctor=doctor
            ).order_by('-prescribed_date')[:10]

            patient_data = {
                'success': True,
                'patient_info': {
                    'id': patient.id,
                    'patient_id': patient.patient_id,
                    'full_name': patient.full_name,
                    'age': patient.age,
                    'gender': patient.gender,
                    'blood_group': patient.blood_group,
                    'height': patient.height,
                    'weight': patient.weight,
                    'bmi': patient.bmi,
                    'contact_number': patient.contact_number,
                    'email': patient.user.email if patient.user else None,
                    'emergency_contact': patient.emergency_contact,
                    'emergency_contact_name': patient.emergency_contact_name,
                    'address': patient.address,
                    'allergies': patient.allergies,
                    'chronic_conditions': patient.chronic_conditions,
                    'insurance_provider': patient.insurance_provider,
                    'insurance_policy_number': patient.insurance_policy_number,
                    'date_of_birth': patient.date_of_birth,
                    'created_at': patient.created_at
                },
                'appointments': [
                    {
                        'id': appt.id,
                        'appointment_id': appt.appointment_id,
                        'date': appt.appointment_date,
                        'time': appt.appointment_time.strftime('%H:%M') if appt.appointment_time else 'N/A',
                        'reason': appt.reason,
                        'status': appt.status,
                        'notes': appt.notes,
                        'doctor_name': appt.doctor.full_name if appt.doctor else 'Unknown',
                        'doctor_specialization': appt.doctor.specialization if appt.doctor else 'General'
                    } for appt in all_appointments[:10]
                ],
                'appointments_with_doctor': [
                    {
                        'id': appt.id,
                        'date': appt.appointment_date,
                        'time': appt.appointment_time.strftime('%H:%M') if appt.appointment_time else 'N/A',
                        'reason': appt.reason,
                        'status': appt.status,
                        'notes': appt.notes
                    } for appt in appointments_with_doctor[:10]
                ],
                'medical_records': [
                    {
                        'id': record.id,
                        'date': record.date,
                        'title': record.title,
                        'description': record.description,
                        'findings': record.findings,
                        'recommendations': record.recommendations,
                        'doctor_name': record.doctor.full_name if record.doctor else 'Unknown'
                    } for record in medical_records
                ],
                'prescriptions': [
                    {
                        'id': pres.id,
                        'prescription_id': pres.prescription_id,
                        'diagnosis': pres.diagnosis,
                        'instructions': pres.instructions,
                        'status': pres.status,
                        'prescribed_date': pres.prescribed_date,
                        'valid_until': pres.valid_until,
                        'pharmacy': pres.pharmacy.name if pres.pharmacy else None,
                        'doctor_name': pres.doctor.full_name if pres.doctor else 'Unknown'
                    } for pres in prescriptions
                ]
            }

            return Response(patient_data)
        except Exception as e:
            logger.error(f"Error in DoctorPatientDetailView: {str(e)}")
            try:
                patient = PatientProfile.objects.get(id=patient_id)
                return Response({
                    'success': True,
                    'patient_info': {
                        'id': patient.id,
                        'full_name': patient.full_name,
                        'patient_id': patient.patient_id,
                        'age': patient.age,
                        'gender': patient.gender,
                        'contact_number': patient.contact_number
                    },
                    'appointments': [],
                    'appointments_with_doctor': [],
                    'medical_records': [],
                    'prescriptions': []
                })
            except:
                return Response({'success': False, 'error': str(e)}, status=400)


class DoctorPrescriptionsView(APIView):
    """Doctor prescriptions view - FIXED with full patient details"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get doctor's prescriptions with FULL patient details"""
        try:
            print(f"\n=== DOCTOR PRESCRIPTIONS REQUEST ===")
            doctor_profile = DoctorProfile.objects.get(user=request.user)
            print(f"Doctor found: {doctor_profile.full_name} (ID: {doctor_profile.id})")

            status_filter = request.GET.get('status', None)
            patient_search = request.GET.get('patient', '')

            # CRITICAL: Use select_related to include patient and user data
            prescriptions = Prescription.objects.filter(
                doctor=doctor_profile
            ).select_related(
                'patient',  # Include patient data
                'patient__user',  # Include user data for patient
                'doctor',  # Include doctor data
                'pharmacy'  # Include pharmacy data
            ).order_by('-prescribed_date')

            print(f"Total prescriptions found: {prescriptions.count()}")

            if status_filter:
                prescriptions = prescriptions.filter(status=status_filter)
                print(f"After status filter '{status_filter}': {prescriptions.count()}")

            if patient_search:
                prescriptions = prescriptions.filter(
                    Q(patient__full_name__icontains=patient_search) |
                    Q(patient__patient_id__icontains=patient_search)
                )
                print(f"After patient search '{patient_search}': {prescriptions.count()}")

            response_data = []
            for prescription in prescriptions:
                # Use utility function to ensure medicines is always an array
                medicines_list = ensure_medicines_list(prescription.medicines)

                # Get FULL patient info with all fields
                patient_info = None
                if prescription.patient:
                    patient_info = {
                        'id': prescription.patient.id,
                        'full_name': prescription.patient.full_name,
                        'patient_id': prescription.patient.patient_id,
                        'date_of_birth': prescription.patient.date_of_birth,
                        'age': prescription.patient.age,  # This uses the @property
                        'gender': prescription.patient.gender,
                        'blood_group': prescription.patient.blood_group,
                        'height': prescription.patient.height,
                        'weight': prescription.patient.weight,
                        'bmi': prescription.patient.bmi,  # This uses the @property
                        'contact_number': prescription.patient.contact_number,
                        'email': prescription.patient.user.email if prescription.patient.user else None,
                        'emergency_contact': prescription.patient.emergency_contact,
                        'emergency_contact_name': prescription.patient.emergency_contact_name,
                        'address': prescription.patient.address,
                        'allergies': prescription.patient.allergies,
                        'chronic_conditions': prescription.patient.chronic_conditions,
                        'insurance_provider': prescription.patient.insurance_provider,
                        'insurance_policy_number': prescription.patient.insurance_policy_number,
                        'created_at': prescription.patient.created_at,
                    }
                else:
                    patient_info = {
                        'id': None,
                        'full_name': 'Unknown Patient',
                        'patient_id': 'N/A',
                        'age': None,
                        'gender': None,
                        'contact_number': None,
                        'email': None
                    }

                # Get doctor info
                doctor_info = None
                if prescription.doctor:
                    doctor_info = {
                        'id': prescription.doctor.id,
                        'full_name': prescription.doctor.full_name,
                        'specialization': prescription.doctor.specialization,
                        'license_number': prescription.doctor.license_number,
                        'qualification': prescription.doctor.qualification,
                        'consultation_fee': float(
                            prescription.doctor.consultation_fee) if prescription.doctor.consultation_fee else 0,
                    }

                # Get pharmacy info
                pharmacy_info = None
                if prescription.pharmacy:
                    pharmacy_info = {
                        'id': prescription.pharmacy.id,
                        'name': prescription.pharmacy.name,
                        'location': prescription.pharmacy.location,
                        'phone': prescription.pharmacy.phone,
                        'email': prescription.pharmacy.email,
                        'is_active': prescription.pharmacy.is_active
                    }

                prescription_data = {
                    'id': prescription.id,
                    'prescription_id': prescription.prescription_id,
                    'patient': patient_info,  # Full patient object

                    # Individual patient fields for easy access
                    'patient_id': prescription.patient.id if prescription.patient else None,
                    'patient_name': prescription.patient.full_name if prescription.patient else 'Unknown',
                    'patient_age': prescription.patient.age if prescription.patient else None,
                    'patient_gender': prescription.patient.gender if prescription.patient else None,
                    'patient_contact': prescription.patient.contact_number if prescription.patient else None,
                    'patient_email': prescription.patient.user.email if prescription.patient and prescription.patient.user else None,
                    'patient_dob': prescription.patient.date_of_birth if prescription.patient else None,
                    'patient_blood_group': prescription.patient.blood_group if prescription.patient else None,

                    'doctor': doctor_info,
                    'doctor_id': prescription.doctor.id if prescription.doctor else None,
                    'doctor_name': prescription.doctor.full_name if prescription.doctor else 'Unknown',
                    'doctor_specialization': prescription.doctor.specialization if prescription.doctor else 'General',

                    'diagnosis': prescription.diagnosis or '',
                    'instructions': prescription.instructions or '',
                    'notes': prescription.notes or '',
                    'status': prescription.status,
                    'prescribed_date': prescription.prescribed_date,
                    'valid_until': prescription.valid_until,
                    'next_followup': prescription.next_followup,

                    'pharmacy': pharmacy_info,
                    'pharmacy_name': prescription.pharmacy.name if prescription.pharmacy else None,
                    'pharmacy_id': prescription.pharmacy.id if prescription.pharmacy else None,
                    'pharmacy_location': prescription.pharmacy.location if prescription.pharmacy else None,

                    'sent_to_pharmacy_at': prescription.sent_to_pharmacy_at,
                    'dispensed_at': prescription.dispensed_at,
                    'created_at': prescription.created_at,

                    'medicines': medicines_list,
                    'medicines_count': len(medicines_list),
                    'total_amount': float(prescription.total_amount) if prescription.total_amount else 0,
                    'total_medicines': len(medicines_list),

                    # Patient summary for quick display
                    'patient_summary': {
                        'name': patient_info['full_name'],
                        'age': patient_info['age'],
                        'gender': patient_info['gender'],
                        'contact': patient_info['contact_number'],
                        'email': patient_info['email'],
                        'patient_id': patient_info['patient_id']
                    },

                    'can_send_to_pharmacy': prescription.status in ['active', 'draft'],
                    'can_edit': prescription.status in ['active', 'draft'],
                    'can_view': True,
                    'actions': {
                        'view': True,
                        'edit': prescription.status in ['active', 'draft'],
                        'send_to_pharmacy': prescription.status in ['active', 'draft'],
                        'print': prescription.status in ['active', 'draft', 'sent_to_pharmacy', 'ready_for_pickup',
                                                         'dispensed']
                    }
                }
                response_data.append(prescription_data)

            print(f"Returning {len(response_data)} prescriptions with FULL patient details")
            return Response(response_data, status=status.HTTP_200_OK)

        except DoctorProfile.DoesNotExist:
            print(f"Doctor profile not found for user: {request.user.username}")
            return Response(
                {'error': 'Doctor profile not found'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            print(f"Error in DoctorPrescriptionsView: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

class DoctorCreatePrescriptionView(APIView):
    """Doctor create prescription view - FIXED VERSION"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Create prescription and auto-create billing - FIXED for patient lookup"""
        try:
            print(f"\n=== PRESCRIPTION CREATION REQUEST ===")
            print(f"Request data: {request.data}")

            # Get doctor profile
            doctor_profile = get_object_or_404(DoctorProfile, user=request.user)
            print(f"Doctor: {doctor_profile.full_name}")

            # ====== CRITICAL FIX: Handle patient lookup properly ======
            patient_data = request.data.get('patient')

            # Try different ways to find the patient
            patient = None

            if patient_data:
                # Case 1: Patient is sent as an object with id
                if isinstance(patient_data, dict) and 'id' in patient_data:
                    try:
                        patient = PatientProfile.objects.get(id=patient_data['id'])
                        print(f"✅ Found patient by object ID: {patient.id}")
                    except PatientProfile.DoesNotExist:
                        print(f"❌ PatientProfile not found by object ID: {patient_data['id']}")

                # Case 2: Patient is sent as a numeric ID
                elif isinstance(patient_data, (int, str)):
                    try:
                        patient_id = int(patient_data)
                        patient = PatientProfile.objects.get(id=patient_id)
                        print(f"✅ Found patient by numeric ID: {patient_id}")
                    except (ValueError, PatientProfile.DoesNotExist):
                        # Try to find by patient_id (string identifier)
                        try:
                            patient = PatientProfile.objects.get(patient_id=str(patient_data))
                            print(f"✅ Found patient by patient_id: {patient_data}")
                        except PatientProfile.DoesNotExist:
                            print(f"❌ PatientProfile not found by ID: {patient_data}")

                # Case 3: Patient is sent as user ID
                elif 'user_id' in request.data:
                    try:
                        user_id = request.data.get('user_id')
                        patient = PatientProfile.objects.get(user_id=user_id)
                        print(f"✅ Found patient by user_id: {user_id}")
                    except PatientProfile.DoesNotExist:
                        print(f"❌ PatientProfile not found for user_id: {user_id}")

            # If still no patient found, return error
            if not patient:
                print(f"❌ Patient not found. Available patients:")
                all_patients = PatientProfile.objects.all()
                for p in all_patients:
                    print(f"   - ID: {p.id}, Name: {p.full_name}, User ID: {p.user.id}")

                return Response({
                    'success': False,
                    'error': 'Patient not found. Please select a valid patient.',
                    'available_patients': [
                        {
                            'id': p.id,
                            'patient_id': p.patient_id,
                            'full_name': p.full_name,
                            'user_id': p.user.id if p.user else None
                        } for p in all_patients
                    ]
                }, status=status.HTTP_400_BAD_REQUEST)

            print(
                f"✅ Patient: {patient.full_name} (PatientProfile ID: {patient.id}, User ID: {patient.user.id if patient.user else 'N/A'})")
            # ===========================================================

            # Get diagnosis
            diagnosis = request.data.get('diagnosis', 'General Diagnosis').strip()

            # Get pharmacy (use default if not specified)
            pharmacy_id = request.data.get('pharmacy_id')
            if pharmacy_id:
                pharmacy = get_object_or_404(Pharmacy, id=pharmacy_id)
            else:
                pharmacy = Pharmacy.objects.filter(is_active=True).first()
                if not pharmacy:
                    pharmacy = Pharmacy.objects.create(
                        name="Hospital Pharmacy",
                        location="Main Building, Ground Floor",
                        phone="+91-1234567890",
                        email="pharmacy@hospital.com",
                        is_active=True
                    )

            # Get and validate medicines
            medicines_data = request.data.get('medicines', [])
            if isinstance(medicines_data, str):
                try:
                    medicines_data = json.loads(medicines_data)
                except:
                    medicines_data = []

            # Ensure it's a list
            if not isinstance(medicines_data, list):
                medicines_data = [medicines_data]

            validated_medicines = []
            total_amount = 0.0
            total_quantity = 0

            for i, medicine in enumerate(medicines_data):
                if isinstance(medicine, dict):
                    # Calculate total price
                    quantity = int(medicine.get('quantity', 1))
                    unit_price = float(medicine.get('unit_price', 0))
                    total_price = quantity * unit_price

                    medicine_data = {
                        'medicine_name': medicine.get('medicine_name', f'Medicine {i + 1}'),
                        'quantity': quantity,
                        'unit_price': unit_price,
                        'total_price': total_price,
                        'dosage': medicine.get('dosage', 'As directed'),
                        'frequency': medicine.get('frequency', 'Once daily'),
                        'duration': medicine.get('duration', 7),
                        'special_instructions': medicine.get('special_instructions', ''),
                    }

                    validated_medicines.append(medicine_data)
                    total_amount += total_price
                    total_quantity += quantity

            # If no medicines but has total_amount in request
            if total_amount == 0 and 'total_amount' in request.data:
                total_amount = float(request.data.get('total_amount', 500.00))

            # Create prescription
            prescription = Prescription.objects.create(
                patient=patient,
                doctor=doctor_profile,
                diagnosis=diagnosis,
                instructions=request.data.get('instructions', '').strip(),
                notes=request.data.get('notes', '').strip(),
                status='active',
                prescribed_date=request.data.get('prescribed_date', timezone.now().date()),
                valid_until=request.data.get('valid_until', timezone.now().date() + timedelta(days=30)),
                pharmacy=pharmacy,
                medicines=validated_medicines,
                total_amount=total_amount,
                total_quantity=total_quantity,
                total_medicines=len(validated_medicines)
            )

            print(f"✅ Prescription created: {prescription.id}")
            print(f"💰 Total amount: {total_amount}")

            # ============ CRITICAL: AUTO-CREATE BILLING ============
            try:
                if total_amount > 0:
                    # Create billing record
                    billing = Billing.objects.create(
                        patient=prescription.patient,
                        prescription=prescription,
                        doctor=prescription.doctor,
                        billing_type='prescription',
                        amount=prescription.total_amount,
                        tax=Decimal('0.00'),
                        discount=Decimal('0.00'),
                        total_amount=prescription.total_amount,
                        status='pending',
                        description=f"Prescription #{prescription.prescription_id} - {prescription.diagnosis or 'Medicines'}",
                        issue_date=timezone.now().date(),
                        due_date=prescription.valid_until or (timezone.now().date() + timedelta(days=30)),
                        items=validated_medicines,
                        notes=f"Prescribed by Dr. {prescription.doctor.full_name if prescription.doctor else 'Unknown'}"
                    )
                    print(f"✅ Created billing {billing.billing_id} for prescription {prescription.id}")

                    # CRITICAL: Link the billing to prescription
                    prescription.billing = billing
                    prescription.save(update_fields=['billing'])
                else:
                    print("⚠️ No amount for prescription, skipping billing creation")
            except Exception as billing_error:
                print(f"⚠️ Error creating billing: {str(billing_error)}")
                import traceback
                traceback.print_exc()
            # =====================================================

            return Response(
                {
                    'success': True,
                    'message': 'Prescription created successfully',
                    'prescription': {
                        'id': prescription.id,
                        'prescription_id': prescription.prescription_id,
                        'patient_id': patient.id,
                        'patient_name': patient.full_name,
                        'doctor_name': doctor_profile.full_name,
                        'diagnosis': prescription.diagnosis,
                        'status': prescription.status,
                        'medicines_count': len(validated_medicines),
                        'total_amount': float(prescription.total_amount),
                        'created_at': prescription.created_at
                    }
                },
                status=status.HTTP_201_CREATED
            )

        except Exception as e:
            print(f"❌ Error creating prescription: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response(
                {'success': False, 'error': f'Failed to create prescription: {str(e)}'},
                status=status.HTTP_400_BAD_REQUEST
            )

# =========================================================
# PATIENT VIEWS
# =========================================================

class PatientProfileView(APIView):
    """Patient profile view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get patient profile"""
        patient = get_object_or_404(PatientProfile, user=request.user)

        return Response({
            'id': patient.id,
            'full_name': patient.full_name,
            'date_of_birth': patient.date_of_birth,
            'gender': patient.gender,
            'blood_group': patient.blood_group,
            'height': patient.height,
            'weight': patient.weight,
            'age': patient.age,
            'bmi': patient.bmi,
            'contact_number': patient.contact_number,
            'emergency_contact': patient.emergency_contact,
            'emergency_contact_name': patient.emergency_contact_name,
            'address': patient.address,
            'allergies': patient.allergies,
            'chronic_conditions': patient.chronic_conditions,
            'insurance_provider': patient.insurance_provider,
            'insurance_policy_number': patient.insurance_policy_number,
            'patient_id': patient.patient_id
        })

    def put(self, request):
        """Update patient profile"""
        patient = get_object_or_404(PatientProfile, user=request.user)

        allowed_fields = [
            'full_name', 'date_of_birth', 'gender', 'blood_group',
            'height', 'weight', 'contact_number', 'emergency_contact',
            'emergency_contact_name', 'address', 'allergies',
            'chronic_conditions', 'insurance_provider', 'insurance_policy_number'
        ]

        for field in allowed_fields:
            if field in request.data:
                setattr(patient, field, request.data[field])

        patient.save()
        return Response({'message': 'Profile updated successfully'})


class PatientAppointmentsView(APIView):
    """Patient appointments view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get patient appointments"""
        try:
            patient = get_object_or_404(PatientProfile, user=request.user)
            appointments = Appointment.objects.filter(patient=patient).order_by('-appointment_date',
                                                                                '-appointment_time')

            appointments_data = []
            for appointment in appointments:
                doctor_fee = appointment.doctor.consultation_fee if appointment.doctor else 500.00
                appointments_data.append({
                    'id': appointment.id,
                    'doctor_id': appointment.doctor.id if appointment.doctor else None,
                    'doctor_name': appointment.doctor.full_name if appointment.doctor else 'Unknown',
                    'doctor_specialization': appointment.doctor.specialization if appointment.doctor else '',
                    'appointment_date': appointment.appointment_date,
                    'appointment_time': appointment.appointment_time.strftime(
                        '%H:%M') if appointment.appointment_time else '00:00',
                    'reason': appointment.reason,
                    'status': appointment.status,
                    'duration': appointment.duration,
                    'symptoms': appointment.symptoms,
                    'consultation_fee': float(doctor_fee),
                    'doctor_fee': float(doctor_fee),
                    'created_at': appointment.created_at
                })

            return Response(appointments_data)
        except Exception as e:
            logger.error(f"Error getting appointments: {str(e)}")
            return Response([], status=200)


class PatientPrescriptionsView(APIView):
    """Patient prescriptions view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get patient prescriptions"""
        try:
            patient = PatientProfile.objects.get(user=request.user)

            prescriptions = Prescription.objects.filter(patient=patient)

            status_filter = request.GET.get('status', None)
            if status_filter:
                prescriptions = prescriptions.filter(status=status_filter)

            prescriptions = prescriptions.order_by('-prescribed_date')

            prescriptions_data = []
            for prescription in prescriptions:
                # FIX: Use utility function to ensure medicines is always an array
                medicines_list = ensure_medicines_list(prescription.medicines)

                # Process each medicine in the list
                processed_medicines = []
                for medicine_data in medicines_list:
                    if isinstance(medicine_data, dict):
                        processed_medicines.append({
                            'medicine_name': medicine_data.get('medicine_name', 'Unknown'),
                            'generic_name': medicine_data.get('generic_name', ''),
                            'dosage': medicine_data.get('dosage', ''),
                            'frequency': medicine_data.get('frequency', ''),
                            'duration': medicine_data.get('duration', ''),
                            'quantity': medicine_data.get('quantity', 1),
                            'special_instructions': medicine_data.get('special_instructions', ''),
                            'unit_price': medicine_data.get('unit_price', 0),
                            'total_price': medicine_data.get('total_price', 0)
                        })
                    else:
                        # Handle cases where medicine_data is not a dict
                        processed_medicines.append({
                            'medicine_name': str(medicine_data),
                            'generic_name': '',
                            'dosage': '',
                            'frequency': '',
                            'duration': '',
                            'quantity': 1,
                            'special_instructions': '',
                            'unit_price': 0,
                            'total_price': 0
                        })

                prescription_data = {
                    'id': prescription.id,
                    'prescription_id': prescription.prescription_id,
                    'diagnosis': prescription.diagnosis,
                    'instructions': prescription.instructions,
                    'notes': prescription.notes,
                    'status': prescription.status,
                    'prescribed_date': prescription.prescribed_date,
                    'valid_until': prescription.valid_until,
                    'next_followup': prescription.next_followup,
                    'doctor_name': prescription.doctor.full_name if prescription.doctor else 'Unknown',
                    'doctor_specialization': prescription.doctor.specialization if prescription.doctor else 'General',
                    'pharmacy_name': prescription.pharmacy.name if prescription.pharmacy else None,
                    'pharmacy_location': prescription.pharmacy.location if prescription.pharmacy else None,
                    'sent_to_pharmacy_at': prescription.sent_to_pharmacy_at,
                    'dispensed_at': prescription.dispensed_at,
                    'medicines': processed_medicines,  # Use processed list
                    'total_amount': float(prescription.total_amount) if prescription.total_amount else 0,
                    'total_medicines': len(processed_medicines),
                    'patient_id': prescription.patient.id if prescription.patient else None,
                    'patient_name': prescription.patient.full_name if prescription.patient else None,
                }

                prescriptions_data.append(prescription_data)

            return Response(prescriptions_data)

        except Exception as e:
            print(f"Error getting prescriptions: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response(
                {'error': 'Failed to fetch prescriptions'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


# =========================================================
# APPOINTMENT VIEWS
# =========================================================

class AvailableDoctorsView(APIView):
    """Available doctors view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get available doctors"""
        doctors = DoctorProfile.objects.filter(is_available=True)
        doctors_data = []
        for doctor in doctors:
            doctors_data.append({
                'id': doctor.id,
                'full_name': doctor.full_name,
                'specialization': doctor.specialization,
                'consultation_fee': float(doctor.consultation_fee),
                'working_days': doctor.working_days,
                'working_hours': doctor.working_hours,
                'qualification': doctor.qualification,
                'bio': doctor.bio,
                'experience': doctor.experience,
                'rating': float(doctor.rating),
                'license_number': doctor.license_number,
                'is_available': doctor.is_available
            })
        return Response(doctors_data)


class AvailableTimeSlotsView(APIView):
    """Available time slots view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, doctor_id, date):
        """Get available time slots"""
        try:
            doctor = get_object_or_404(DoctorProfile, id=doctor_id)

            try:
                appointment_date = datetime.strptime(date, '%Y-%m-%d').date()
            except ValueError:
                return Response({'error': 'Invalid date format. Use YYYY-MM-DD'}, status=400)

            appointment_day = appointment_date.strftime('%A')
            working_days_str = doctor.working_days or "Monday-Friday"

            working_days = []
            if working_days_str:
                if '-' in working_days_str and ' ' not in working_days_str.replace(' ', ''):
                    try:
                        days_range = working_days_str.split('-')
                        if len(days_range) == 2:
                            all_days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
                            start_day = days_range[0].strip()
                            end_day = days_range[1].strip()

                            if start_day in all_days and end_day in all_days:
                                start_idx = all_days.index(start_day)
                                end_idx = all_days.index(end_day)
                                working_days = all_days[start_idx:end_idx + 1]
                            else:
                                working_days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
                    except:
                        working_days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
                elif ',' in working_days_str:
                    working_days = [day.strip() for day in working_days_str.split(',')]
                else:
                    working_days = [working_days_str.strip()]

            if not working_days:
                working_days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']

            if appointment_day not in working_days:
                return Response({
                    'doctor': doctor.full_name,
                    'date': date,
                    'day': appointment_day,
                    'working_days': working_days,
                    'available_slots': [],
                    'message': f'Doctor does not work on {appointment_day}'
                })

            booked_appointments = Appointment.objects.filter(
                doctor=doctor,
                appointment_date=appointment_date,
                status__in=['Scheduled', 'Confirmed']
            )

            booked_times = [appt.appointment_time.strftime('%H:%M') for appt in booked_appointments]

            available_slots = []
            working_hours = doctor.working_hours or "9:00 AM - 5:00 PM"

            try:
                start_str, end_str = working_hours.split('-')

                def parse_time(time_str):
                    time_str = time_str.strip().upper()
                    if 'AM' in time_str or 'PM' in time_str:
                        time_part = time_str.replace('AM', '').replace('PM', '').strip()
                        hour_min = time_part.split(':')
                        hour = int(hour_min[0])
                        minute = int(hour_min[1]) if len(hour_min) > 1 else 0

                        if 'PM' in time_str and hour != 12:
                            hour += 12
                        if 'AM' in time_str and hour == 12:
                            hour = 0

                        return datetime.strptime(f"{hour:02d}:{minute:02d}", "%H:%M").time()
                    else:
                        return datetime.strptime(time_str, "%H:%M").time()

                start_time = parse_time(start_str)
                end_time = parse_time(end_str)

            except Exception as e:
                start_time = datetime.strptime("09:00", "%H:%M").time()
                end_time = datetime.strptime("17:00", "%H:%M").time()

            current_time = datetime.combine(appointment_date, start_time)
            end_datetime = datetime.combine(appointment_date, end_time)

            while current_time < end_datetime:
                time_str = current_time.time().strftime('%H:%M')
                is_booked = time_str in booked_times

                if not is_booked:
                    display_time = current_time.strftime('%I:%M %p').lstrip('0')
                    available_slots.append({
                        'time': time_str,
                        'display': display_time,
                        'is_booked': False
                    })

                current_time += timedelta(minutes=30)

            return Response({
                'doctor': doctor.full_name,
                'date': date,
                'day': appointment_day,
                'working_days': working_days,
                'available_slots': available_slots,
                'working_hours': doctor.working_hours,
                'booked_count': len(booked_times)
            })

        except Exception as e:
            logger.error(f"Error getting available slots: {str(e)}")

            default_slots = [
                {'time': '09:00', 'display': '9:00 AM', 'is_booked': False},
                {'time': '09:30', 'display': '9:30 AM', 'is_booked': False},
                {'time': '10:00', 'display': '10:00 AM', 'is_booked': False},
                {'time': '10:30', 'display': '10:30 AM', 'is_booked': False},
                {'time': '11:00', 'display': '11:00 AM', 'is_booked': False},
                {'time': '14:00', 'display': '2:00 PM', 'is_booked': False},
                {'time': '14:30', 'display': '2:30 PM', 'is_booked': False},
                {'time': '15:00', 'display': '3:00 PM', 'is_booked': False},
                {'time': '15:30', 'display': '3:30 PM', 'is_booked': False},
                {'time': '16:00', 'display': '4:00 PM', 'is_booked': False},
            ]

            return Response({
                'doctor': 'Test Doctor',
                'date': date,
                'available_slots': default_slots,
                'note': 'Using default slots due to error'
            })


class CreateAppointmentView(APIView):
    """Create appointment view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Create appointment"""
        try:
            print(f"=== APPOINTMENT CREATION REQUEST ===")
            print(f"User: {request.user.username}")
            print(f"Request data: {request.data}")

            try:
                patient = PatientProfile.objects.get(user=request.user)
                print(f"Patient: {patient.full_name} (ID: {patient.id})")
            except PatientProfile.DoesNotExist:
                return Response({'error': 'Patient profile not found'}, status=404)

            # FIX: Accept both 'doctor' and 'doctor_id' from frontend
            doctor_id = request.data.get('doctor') or request.data.get('doctor_id')
            if not doctor_id:
                return Response({'error': 'Doctor ID is required'}, status=400)

            try:
                doctor = DoctorProfile.objects.get(id=doctor_id)
                print(f"Doctor: {doctor.full_name} (ID: {doctor.id})")
            except DoctorProfile.DoesNotExist:
                return Response({'error': 'Doctor not found'}, status=404)

            appointment_date = request.data.get('appointment_date')
            appointment_time = request.data.get('appointment_time')

            if not appointment_date:
                return Response({'error': 'Appointment date is required'}, status=400)
            if not appointment_time:
                return Response({'error': 'Appointment time is required'}, status=400)

            # Parse time
            from datetime import datetime
            appointment_time_str = str(appointment_time).strip().upper()

            try:
                # Try to parse time in various formats
                time_formats = ['%H:%M:%S', '%H:%M', '%I:%M:%S%p', '%I:%M%p']
                time_obj = None

                for fmt in time_formats:
                    try:
                        time_obj = datetime.strptime(appointment_time_str, fmt).time()
                        break
                    except ValueError:
                        continue

                if not time_obj:
                    return Response({'error': 'Invalid time format'}, status=400)

                appointment_time = time_obj.strftime('%H:%M')

            except ValueError as e:
                print(f"Time parsing error: {e}")
                return Response({'error': 'Invalid time format'}, status=400)

            print(f"Parsed appointment time: {appointment_time}")

            # Check for existing appointment
            existing = Appointment.objects.filter(
                doctor=doctor,
                appointment_date=appointment_date,
                appointment_time=appointment_time,
                status__in=['Scheduled', 'Confirmed']
            ).exists()

            if existing:
                return Response({'error': 'This time slot is already booked'}, status=400)

            # Create appointment
            appointment_data = {
                'patient': patient,
                'doctor': doctor,
                'appointment_date': appointment_date,
                'appointment_time': appointment_time,
                'reason': request.data.get('reason', 'Regular Checkup'),
                'symptoms': request.data.get('symptoms', ''),
                'status': 'Scheduled',
                'duration': request.data.get('duration', 30),
                'notes': request.data.get('notes', '')
            }

            appointment = Appointment.objects.create(**appointment_data)
            print(f"✅ Appointment created: {appointment.id}")

            # Create billing record
            try:
                consultation_fee = float(doctor.consultation_fee) if doctor.consultation_fee else 500.00

                billing = Billing.objects.create(
                    patient=patient,
                    appointment=appointment,
                    doctor=doctor,
                    billing_type='appointment',
                    amount=consultation_fee,
                    tax=0.00,
                    discount=0.00,
                    total_amount=consultation_fee,
                    status='pending',
                    description=f"Consultation with Dr. {doctor.full_name} - {doctor.specialization}",
                    issue_date=timezone.now().date(),
                    due_date=appointment_date,
                    items=[{
                        'name': f'Consultation with Dr. {doctor.full_name}',
                        'description': f'{doctor.specialization} Consultation',
                        'quantity': 1,
                        'unit_price': consultation_fee,
                        'total': consultation_fee,
                        'type': 'consultation'
                    }],
                    notes=f'Appointment on {appointment_date} at {appointment_time}'
                )
                print(f"✅ Created billing {billing.billing_id} for appointment {appointment.id}")

            except Exception as e:
                logger.error(f"Error creating billing record: {str(e)}")
                billing = None

            return Response({
                'message': 'Appointment created successfully',
                'appointment_id': appointment.id,
                'appointment': {
                    'id': appointment.id,
                    'appointment_id': appointment.appointment_id,
                    'doctor_name': doctor.full_name,
                    'doctor_specialization': doctor.specialization,
                    'appointment_date': appointment.appointment_date,
                    'appointment_time': appointment.appointment_time,
                    'reason': appointment.reason,
                    'status': appointment.status,
                    'consultation_fee': float(doctor.consultation_fee) if doctor.consultation_fee else 500.00
                },
                'billing_created': billing is not None,
                'billing_id': billing.billing_id if billing else None
            }, status=201)

        except Exception as e:
            logger.error(f"Error creating appointment: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response({'error': str(e)}, status=400)


class CancelAppointmentView(APIView):
    """Cancel appointment view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def put(self, request, appointment_id):
        """Cancel appointment"""
        try:
            appointment = Appointment.objects.get(id=appointment_id)
            patient = get_object_or_404(PatientProfile, user=request.user)

            if appointment.patient != patient:
                return Response({'error': 'Unauthorized to cancel this appointment'}, status=403)

            appointment.status = 'Cancelled'
            appointment.save()

            return Response({'message': 'Appointment cancelled successfully'})
        except Appointment.DoesNotExist:
            return Response({'error': 'Appointment not found'}, status=404)
        except Exception as e:
            return Response({'error': str(e)}, status=500)


# =========================================================
# NEW: APPOINTMENT BOOKING VIEWS (MISSING ENDPOINTS)
# =========================================================

# Add to your views.py file
from django.db.models import Q


class SpecializationsView(APIView):
    """
    Get list of available specializations
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            print("SpecializationsView: Getting specializations...")

            # Try to import with proper error handling
            try:
                from .models import DoctorProfile
                print("SpecializationsView: DoctorProfile imported")
            except ImportError as e:
                print(f"SpecializationsView: Import error: {e}")
                # Return default specializations
                return self._return_default_specializations()

            # Try to query with error handling
            try:
                # First check if DoctorProfile table exists
                from django.db import connection
                from django.db.utils import ProgrammingError

                # Test if table exists by doing a simple count
                doctor_count = DoctorProfile.objects.count()
                print(f"SpecializationsView: Doctor count: {doctor_count}")

                # Get unique specializations
                specializations = DoctorProfile.objects.filter(
                    specialization__isnull=False
                ).exclude(
                    specialization=''
                ).values_list('specialization', flat=True).distinct()

                spec_list = list(specializations)
                print(f"SpecializationsView: Found specializations: {spec_list}")

                # If no specializations, return defaults
                if not spec_list:
                    return self._return_default_specializations()

                # Format for frontend
                formatted_specs = [
                    {'id': i + 1, 'name': spec}
                    for i, spec in enumerate(spec_list) if spec
                ]

                print(f"SpecializationsView: Returning {len(formatted_specs)} specializations")

                return Response({
                    'success': True,
                    'specializations': formatted_specs,
                    'count': len(formatted_specs)
                }, status=200)

            except Exception as query_error:
                print(f"SpecializationsView: Query error: {query_error}")
                return self._return_default_specializations()

        except Exception as e:
            print(f"SpecializationsView: General error: {e}")
            return self._return_default_specializations()

    def _return_default_specializations(self):
        """Return default specializations as fallback"""
        default_specs = [
            {'id': 1, 'name': 'General Practitioner'},
            {'id': 2, 'name': 'Cardiology'},
            {'id': 3, 'name': 'Dermatology'},
            {'id': 4, 'name': 'Pediatrics'},
            {'id': 5, 'name': 'Orthopedics'},
            {'id': 6, 'name': 'Neurology'},
            {'id': 7, 'name': 'Gynecology'},
            {'id': 8, 'name': 'ENT'},
            {'id': 9, 'name': 'Psychiatry'},
        ]

        return Response({
            'success': True,
            'specializations': default_specs,
            'count': len(default_specs),
            'note': 'Using default specializations'
        }, status=200)


# Doctors by Specialization View
class DoctorsBySpecializationView(APIView):
    """
    Get doctors by specialization
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, specialization):
        try:
            print(f"Fetching doctors for specialization: {specialization}")

            # Clean specialization string
            specialization = specialization.strip()

            # Query doctors with this specialization
            from .models import DoctorProfile
            doctors = DoctorProfile.objects.filter(
                is_active=True,
                specialization__icontains=specialization
            ).select_related('user')

            print(f"Found {doctors.count()} doctors")

            # If no doctors found with exact match, try partial match
            if not doctors.exists():
                # Split specialization into words and search for each
                words = specialization.split()
                if len(words) > 1:
                    query = Q()
                    for word in words:
                        if len(word) > 3:  # Only search for words longer than 3 chars
                            query |= Q(specialization__icontains=word)

                    if query:
                        doctors = DoctorProfile.objects.filter(
                            is_active=True
                        ).filter(query).select_related('user')

                        print(f"Found {doctors.count()} doctors with partial match")

            # If still no doctors, return all active doctors
            if not doctors.exists():
                doctors = DoctorProfile.objects.filter(
                    is_active=True
                ).select_related('user')

                print(f"Found {doctors.count()} active doctors (fallback)")

            # Serialize doctors
            doctor_list = []
            for doctor in doctors:
                doctor_data = {
                    'id': doctor.id,
                    'full_name': f"Dr. {doctor.user.get_full_name() or doctor.user.username}",
                    'specialization': doctor.specialization or 'General Physician',
                    'qualification': doctor.qualification or 'MBBS',
                    'experience': f"{doctor.years_of_experience or 5} years" if doctor.years_of_experience else "5+ years",
                    'consultation_fee': doctor.consultation_fee or 500,
                    'is_available': doctor.is_available,
                    'hospital': doctor.hospital or 'Hospital',
                    'phone': doctor.phone or '',
                    'email': doctor.user.email,
                    'bio': doctor.bio or 'Experienced healthcare professional',
                }
                doctor_list.append(doctor_data)

            print(f"Returning {len(doctor_list)} doctors")
            return Response({
                'success': True,
                'doctors': doctor_list,
                'count': len(doctor_list),
                'specialization': specialization
            }, status=200)

        except Exception as e:
            print(f"Error fetching doctors by specialization: {str(e)}")
            return Response({
                'success': False,
                'error': str(e),
                'doctors': [],
                'count': 0
            }, status=500)


# Available Time Slots View
class AvailableTimeSlotsView(APIView):
    """
    Get available time slots for a doctor on a specific date
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, doctor_id, date):
        try:
            print(f"Fetching slots for doctor {doctor_id} on {date}")

            # Parse the date
            from datetime import datetime, timedelta
            try:
                slot_date = datetime.strptime(date, '%Y-%m-%d').date()
            except:
                return Response({
                    'success': False,
                    'error': 'Invalid date format. Use YYYY-MM-DD',
                    'available_slots': []
                }, status=400)

            # Check if date is in the past
            today = datetime.now().date()
            if slot_date < today:
                return Response({
                    'success': True,
                    'available_slots': [],
                    'message': 'Date is in the past'
                }, status=200)

            # Get doctor's working hours (you might want to store this in the DoctorProfile model)
            working_hours = {
                'start': 9,  # 9 AM
                'end': 17,  # 5 PM
                'lunch_start': 13,  # 1 PM
                'lunch_end': 14,  # 2 PM
            }

            # Generate time slots (30-minute intervals)
            slots = []
            current_hour = working_hours['start']

            while current_hour < working_hours['end']:
                # Skip lunch break
                if current_hour >= working_hours['lunch_start'] and current_hour < working_hours['lunch_end']:
                    current_hour = working_hours['lunch_end']
                    continue

                # Format time
                hour = int(current_hour)
                minute = int((current_hour - hour) * 60)

                # Create time string
                time_str = f"{hour:02d}:{minute:02d}"
                display_time = f"{hour:02d}:{minute:02d}"

                # Check if this slot is already booked
                from .models import Appointment
                is_booked = Appointment.objects.filter(
                    doctor_id=doctor_id,
                    appointment_date=slot_date,
                    appointment_time__startswith=time_str,
                    status__in=['scheduled', 'confirmed']
                ).exists()

                slots.append({
                    'time': time_str,
                    'display': display_time,
                    'is_booked': is_booked,
                    'is_available': not is_booked
                })

                # Increment by 30 minutes
                current_hour += 0.5

            # Filter out booked slots
            available_slots = [slot for slot in slots if not slot['is_booked']]

            print(f"Generated {len(available_slots)} available slots out of {len(slots)} total")

            return Response({
                'success': True,
                'available_slots': available_slots,
                'total_slots': len(slots),
                'date': date,
                'doctor_id': doctor_id
            }, status=200)

        except Exception as e:
            print(f"Error generating time slots: {str(e)}")
            return Response({
                'success': False,
                'error': str(e),
                'available_slots': []
            }, status=500)


# In views.py - add debug endpoint
class DebugDoctorsView(APIView):
    """
    Debug endpoint to check doctors in database
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            from .models import DoctorProfile

            doctors = DoctorProfile.objects.all()

            doctor_list = []
            for doctor in doctors:
                doctor_list.append({
                    'id': doctor.id,
                    'name': doctor.user.get_full_name(),
                    'specialization': doctor.specialization,
                    'is_active': doctor.is_active,
                    'is_available': doctor.is_available,
                })

            return Response({
                'total_doctors': doctors.count(),
                'doctors': doctor_list
            }, status=200)

        except Exception as e:
            return Response({
                'error': str(e)
            }, status=500)


class AvailableDoctorsDetailedView(APIView):
    """Get available doctors with detailed filtering"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all available doctors with optional filtering"""
        try:
            specialization_filter = request.GET.get('specialization', None)
            min_experience = request.GET.get('min_experience', None)
            max_fee = request.GET.get('max_fee', None)
            search = request.GET.get('search', None)

            # Start with all available doctors
            doctors = DoctorProfile.objects.filter(is_available=True)

            # Apply filters
            if specialization_filter:
                doctors = doctors.filter(specialization__iexact=specialization_filter)

            if min_experience:
                try:
                    min_exp = int(min_experience)
                    doctors = doctors.filter(experience__gte=min_exp)
                except ValueError:
                    pass

            if max_fee:
                try:
                    max_fee_float = float(max_fee)
                    doctors = doctors.filter(consultation_fee__lte=max_fee_float)
                except ValueError:
                    pass

            if search:
                doctors = doctors.filter(
                    Q(full_name__icontains=search) |
                    Q(specialization__icontains=search) |
                    Q(qualification__icontains=search)
                )

            # Order by rating, then experience
            doctors = doctors.order_by('-rating', '-experience')

            doctors_data = []
            for doctor in doctors:
                doctors_data.append({
                    'id': doctor.id,
                    'full_name': doctor.full_name,
                    'specialization': doctor.specialization,
                    'experience': doctor.experience,
                    'qualification': doctor.qualification,
                    'consultation_fee': float(doctor.consultation_fee),
                    'is_available': doctor.is_available,
                    'bio': doctor.bio,
                    'working_days': doctor.working_days,
                    'working_hours': doctor.working_hours,
                    'rating': float(doctor.rating),
                    'license_number': doctor.license_number,
                    'email': doctor.user.email if doctor.user else None,
                    'department': doctor.department.name if doctor.department else None
                })

            return Response({
                'success': True,
                'count': len(doctors_data),
                'doctors': doctors_data
            })

        except Exception as e:
            logger.error(f"Error in AvailableDoctorsDetailedView: {str(e)}")
            return Response({
                'success': False,
                'error': str(e),
                'doctors': []
            }, status=400)


# =========================================================
# PHARMACY & PHARMACIST VIEWS
# =========================================================
# In your views.py - REPLACE the PharmacistPrescriptionsView with this:

class PharmacistPrescriptionsView(APIView):
    """Get prescriptions for pharmacist - FIXED VERSION"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all prescriptions for pharmacist - FIXED"""
        try:
            user = request.user
            print(f"\n🏥 PHARMACIST PRESCRIPTIONS REQUEST")
            print(f"User: {user.username}")

            # Check if user is a pharmacist
            if not user.groups.filter(name='Pharmacist').exists() and not user.is_staff:
                return Response({
                    'success': False,
                    'message': 'Only pharmacists can view pharmacy prescriptions'
                }, status=403)

            # Get pharmacist profile
            try:
                pharmacist = PharmacistProfile.objects.get(user=user)
                pharmacy = pharmacist.pharmacy
                print(f"Pharmacist: {pharmacist.full_name}")
                print(f"Pharmacy: {pharmacy.name if pharmacy else 'No pharmacy assigned'}")
            except PharmacistProfile.DoesNotExist:
                # If no pharmacist profile, use default pharmacy
                pharmacy = Pharmacy.objects.filter(is_active=True).first()
                if not pharmacy:
                    return Response({
                        'success': False,
                        'message': 'No pharmacy found'
                    }, status=404)
                print(f"Using default pharmacy: {pharmacy.name}")

            # Get status filter
            status_filter = request.GET.get('status', None)

            # ====== CRITICAL: Query for pharmacy prescriptions ======
            # First, get all prescriptions that should be in pharmacy
            if pharmacy:
                prescriptions = Prescription.objects.filter(
                    Q(pharmacy=pharmacy) |
                    Q(status__in=['sent_to_pharmacy', 'processing', 'ready_for_pickup'])
                ).select_related(
                    'patient', 'doctor', 'pharmacy'
                ).order_by('-sent_to_pharmacy_at', '-created_at')
            else:
                # If no specific pharmacy, show all pharmacy-related prescriptions
                prescriptions = Prescription.objects.filter(
                    status__in=['sent_to_pharmacy', 'processing', 'ready_for_pickup']
                ).select_related(
                    'patient', 'doctor', 'pharmacy'
                ).order_by('-sent_to_pharmacy_at', '-created_at')

            print(f"Total prescriptions in system: {Prescription.objects.count()}")
            print(f"Filtered prescriptions: {prescriptions.count()}")

            # Apply status filter if provided
            if status_filter:
                prescriptions = prescriptions.filter(status=status_filter)
                print(f"After status filter '{status_filter}': {prescriptions.count()}")

            # Prepare response data
            prescriptions_data = []
            for prescription in prescriptions:
                try:
                    # Get medicines count
                    medicine_count = 0
                    if prescription.medicines:
                        if isinstance(prescription.medicines, list):
                            medicine_count = len(prescription.medicines)
                        elif isinstance(prescription.medicines, str):
                            try:
                                meds = json.loads(prescription.medicines)
                                medicine_count = len(meds) if isinstance(meds, list) else 0
                            except:
                                medicine_count = 0

                    prescription_data = {
                        'id': prescription.id,
                        'prescription_id': prescription.prescription_id,
                        'patient': {
                            'id': prescription.patient.id if prescription.patient else None,
                            'full_name': prescription.patient.full_name if prescription.patient else 'Unknown Patient',
                            'patient_id': prescription.patient.patient_id if prescription.patient else None,
                            'contact_number': prescription.patient.contact_number if prescription.patient else None,
                            'age': prescription.patient.age if prescription.patient else None,
                            'gender': prescription.patient.gender if prescription.patient else None,
                        },
                        'doctor': {
                            'id': prescription.doctor.id if prescription.doctor else None,
                            'full_name': prescription.doctor.full_name if prescription.doctor else 'Unknown Doctor',
                            'specialization': prescription.doctor.specialization if prescription.doctor else 'General',
                        },
                        'diagnosis': prescription.diagnosis or '',
                        'status': prescription.status,
                        'prescribed_date': prescription.prescribed_date,
                        'sent_to_pharmacy_at': prescription.sent_to_pharmacy_at,
                        'pharmacy': {
                            'id': prescription.pharmacy.id if prescription.pharmacy else None,
                            'name': prescription.pharmacy.name if prescription.pharmacy else 'Hospital Pharmacy',
                        } if prescription.pharmacy else None,
                        'total_amount': float(prescription.total_amount) if prescription.total_amount else 0,
                        'medicine_count': medicine_count,
                        'medicines': prescription.medicines if prescription.medicines else [],
                        'instructions': prescription.instructions or '',
                        'notes': prescription.notes or '',
                        'created_at': prescription.created_at,

                        # Status-specific fields
                        'is_pending': prescription.status == 'sent_to_pharmacy',
                        'is_processing': prescription.status == 'processing',
                        'is_ready': prescription.status == 'ready_for_pickup',
                        'is_dispensed': prescription.status == 'dispensed',
                    }
                    prescriptions_data.append(prescription_data)

                except Exception as e:
                    print(f"❌ Error processing prescription {prescription.id}: {e}")
                    continue

            print(f"✅ Returning {len(prescriptions_data)} prescriptions")

            return Response({
                'success': True,
                'pharmacy': {
                    'id': pharmacy.id if pharmacy else None,
                    'name': pharmacy.name if pharmacy else 'Hospital Pharmacy',
                    'location': pharmacy.location if pharmacy else '',
                },
                'pharmacist': {
                    'full_name': pharmacist.full_name if pharmacist else user.get_full_name(),
                    'license_number': pharmacist.license_number if pharmacist else 'N/A',
                },
                'prescriptions': prescriptions_data,
                'count': len(prescriptions_data),
                'statistics': {
                    'total': len(prescriptions_data),
                    'sent_to_pharmacy': prescriptions.filter(status='sent_to_pharmacy').count(),
                    'processing': prescriptions.filter(status='processing').count(),
                    'ready_for_pickup': prescriptions.filter(status='ready_for_pickup').count(),
                    'dispensed': prescriptions.filter(status='dispensed').count(),
                }
            })

        except Exception as e:
            print(f"❌ Error in PharmacistPrescriptionsView: {str(e)}")
            import traceback
            traceback.print_exc()

            # Return empty data instead of error
            return Response({
                'success': False,
                'error': str(e),
                'prescriptions': [],
                'count': 0
            })


# In your views.py - Add this endpoint for debugging

class CheckPrescriptionStatusView(APIView):
    """Debug endpoint to check prescription status"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Check all prescriptions and their status"""
        user = request.user
        print(f"\n🔍 CHECKING ALL PRESCRIPTIONS")

        all_prescriptions = Prescription.objects.select_related(
            'patient', 'doctor', 'pharmacy'
        ).all()

        result = []
        for p in all_prescriptions:
            result.append({
                'id': p.id,
                'prescription_id': p.prescription_id,
                'patient': p.patient.full_name if p.patient else 'No patient',
                'doctor': p.doctor.full_name if p.doctor else 'No doctor',
                'status': p.status,
                'pharmacy': p.pharmacy.name if p.pharmacy else 'No pharmacy',
                'sent_to_pharmacy_at': p.sent_to_pharmacy_at,
                'total_amount': float(p.total_amount) if p.total_amount else 0,
                'created_at': p.created_at,
            })

        # Group by status
        status_counts = {}
        for p in all_prescriptions:
            status_counts[p.status] = status_counts.get(p.status, 0) + 1

        print(f"Status counts: {status_counts}")

        return Response({
            'total': all_prescriptions.count(),
            'status_counts': status_counts,
            'prescriptions': result
        })

class PharmacistDashboardView(APIView):
    """Pharmacist dashboard view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get pharmacist dashboard"""
        if not request.user.groups.filter(name='Pharmacist').exists():
            return Response({'error': 'Unauthorized'}, status=403)

        try:
            pharmacist = PharmacistProfile.objects.get(user=request.user)
            pharmacy = pharmacist.pharmacy

            # Prescription statistics
            total_prescriptions = Prescription.objects.filter(pharmacy=pharmacy).count()
            pending_prescriptions = Prescription.objects.filter(
                pharmacy=pharmacy,
                status='sent_to_pharmacy'
            ).count()
            ready_prescriptions = Prescription.objects.filter(
                pharmacy=pharmacy,
                status='ready_for_pickup'
            ).count()
            dispensed_today = Prescription.objects.filter(
                pharmacy=pharmacy,
                status='dispensed',
                dispensed_at__date=timezone.now().date()
            ).count()

            # Medicine statistics
            total_medicines = Medicine.objects.filter(pharmacy=pharmacy).count()
            in_stock_medicines = Medicine.objects.filter(
                pharmacy=pharmacy,
                quantity__gt=0,
                is_available=True
            ).count()
            out_of_stock_medicines = Medicine.objects.filter(
                pharmacy=pharmacy,
                quantity=0
            ).count()
            low_stock_medicines = Medicine.objects.filter(
                pharmacy=pharmacy,
                quantity__lte=F('reorder_level'),
                quantity__gt=0,
                is_available=True
            ).count()

            # Calculate total inventory value
            medicines = Medicine.objects.filter(pharmacy=pharmacy)
            total_inventory_value = sum([float(m.quantity * m.unit_price) for m in medicines])

            # Recent prescriptions
            recent_prescriptions = Prescription.objects.filter(
                pharmacy=pharmacy
            ).order_by('-sent_to_pharmacy_at')[:5]

            # Low stock medicines (for alert)
            low_stock_list = Medicine.objects.filter(
                pharmacy=pharmacy,
                quantity__lte=F('reorder_level'),
                quantity__gt=0,
                is_available=True
            ).order_by('quantity')[:10]

            return Response({
                'stats': {
                    'prescriptions': {
                        'total': total_prescriptions,
                        'pending': pending_prescriptions,
                        'ready': ready_prescriptions,
                        'dispensed_today': dispensed_today
                    },
                    'medicines': {
                        'total': total_medicines,
                        'in_stock': in_stock_medicines,
                        'out_of_stock': out_of_stock_medicines,
                        'low_stock': low_stock_medicines,
                        'total_inventory_value': total_inventory_value
                    }
                },
                'recent_prescriptions': PrescriptionSerializer(recent_prescriptions, many=True).data,
                'low_stock_medicines': MedicineSerializer(low_stock_list, many=True).data,
                'pharmacy': PharmacySerializer(pharmacy).data,
                'pharmacist': {
                    'full_name': pharmacist.full_name,
                    'license_number': pharmacist.license_number
                }
            })
        except PharmacistProfile.DoesNotExist:
            return Response({'error': 'Pharmacist profile not found'}, status=404)


# In views.py, add this debug view:
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def debug_medicines_count(request):
    """Debug: Get count of all medicines"""
    total_medicines = Medicine.objects.count()
    all_medicines = Medicine.objects.all()

    medicine_list = []
    for med in all_medicines:
        medicine_list.append({
            'id': med.id,
            'name': med.name,
            'pharmacy': med.pharmacy.name if med.pharmacy else 'No pharmacy',
            'pharmacy_id': med.pharmacy.id if med.pharmacy else None,
            'quantity': med.quantity,
            'is_available': med.is_available
        })

    return Response({
        'total_medicines': total_medicines,
        'medicines': medicine_list
    })


# =========================================================
# MEDICINE VIEWS FOR PHARMACY
# =========================================================

# In views.py - Update PharmacyMedicinesView


class PharmacyMedicinesView(APIView):
    """Get medicines for pharmacy and doctors"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all medicines - accessible by doctors, pharmacists, and admins"""
        try:
            user = request.user
            print(f"🔍 PharmacyMedicinesView called by user: {user.username}")

            # Get all medicines from ALL pharmacies (not just the default one)
            medicines = Medicine.objects.all().select_related('pharmacy')

            print(f"🔍 Total medicines in database: {medicines.count()}")

            # Apply filters
            search = request.GET.get('search', '')
            category = request.GET.get('category', '')

            if search:
                medicines = medicines.filter(
                    Q(name__icontains=search) |
                    Q(generic_name__icontains=search) |
                    Q(brand__icontains=search) |
                    Q(medicine_id__icontains=search)
                )

            if category and category != 'all':
                medicines = medicines.filter(category=category)

            # Order medicines
            medicines = medicines.order_by('name', 'id')

            print(f"🔍 After filters: {medicines.count()} medicines")

            # Serialize data
            medicines_data = []
            for medicine in medicines:
                try:
                    # Get pharmacy info safely
                    pharmacy_name = medicine.pharmacy.name if medicine.pharmacy else "Main Pharmacy"
                    pharmacy_id = medicine.pharmacy.id if medicine.pharmacy else None

                    medicines_data.append({
                        'id': medicine.id,
                        'medicine_id': medicine.medicine_id or f"MED-{medicine.id}",
                        'name': medicine.name,
                        'generic_name': medicine.generic_name or '',
                        'brand': medicine.brand or 'Generic',
                        'category': medicine.category or 'tablet',
                        'strength': medicine.strength or '',
                        'form': medicine.form or '',
                        'specialization': medicine.specialization or 'General',
                        'quantity': medicine.quantity or 0,
                        'unit_price': float(medicine.unit_price) if medicine.unit_price else 0.0,
                        'reorder_level': medicine.reorder_level or 10,
                        'expiry_date': medicine.expiry_date,
                        'batch_number': medicine.batch_number or '',
                        'description': medicine.description or '',
                        'side_effects': medicine.side_effects or '',
                        'precautions': medicine.precautions or '',
                        'is_available': medicine.is_available if hasattr(medicine, 'is_available') else True,
                        'requires_prescription': medicine.requires_prescription if hasattr(medicine,
                                                                                           'requires_prescription') else True,
                        'pharmacy_id': pharmacy_id,
                        'pharmacy_name': pharmacy_name,
                        'created_at': medicine.created_at,
                        'updated_at': medicine.updated_at,
                    })
                except Exception as e:
                    print(f"❌ Error serializing medicine {medicine.id}: {e}")
                    import traceback
                    traceback.print_exc()
                    continue

            print(f"✅ Successfully serialized {len(medicines_data)} medicines")

            return Response({
                'success': True,
                'count': len(medicines_data),
                'medicines': medicines_data
            })

        except Exception as e:
            print(f"❌ Error in PharmacyMedicinesView: {str(e)}")
            import traceback
            traceback.print_exc()

            # For debugging, return mock data if no real data
            return Response({
                'success': True,
                'count': 0,
                'medicines': [],
                'debug_message': str(e)
            })


class CreateMedicineView(APIView):
    """Create medicine view for pharmacy"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Create new medicine"""
        try:
            print(f"\n=== CREATE MEDICINE REQUEST ===")
            print(f"Request data: {request.data}")

            # Get pharmacist and pharmacy
            try:
                pharmacist = PharmacistProfile.objects.get(user=request.user)
                pharmacy = pharmacist.pharmacy
            except PharmacistProfile.DoesNotExist:
                pharmacy = Pharmacy.objects.filter(is_active=True).first()
                if not pharmacy:
                    return Response({
                        'success': False,
                        'error': 'No pharmacy found'
                    }, status=404)

            # Validate required fields
            required_fields = ['name', 'category', 'strength', 'unit_price']
            for field in required_fields:
                if field not in request.data or not request.data[field]:
                    return Response({
                        'success': False,
                        'error': f'{field} is required'
                    }, status=400)

            # Create medicine
            medicine = Medicine.objects.create(
                pharmacy=pharmacy,
                name=request.data.get('name'),
                generic_name=request.data.get('generic_name', ''),
                brand=request.data.get('brand', ''),
                category=request.data.get('category'),
                strength=request.data.get('strength'),
                form=request.data.get('form', ''),
                specialization=request.data.get('specialization', 'general'),

                # Inventory
                quantity=int(request.data.get('quantity', 0)),
                unit_price=float(request.data.get('unit_price', 0)),
                reorder_level=int(request.data.get('reorder_level', 10)),
                expiry_date=request.data.get('expiry_date', None),
                batch_number=request.data.get('batch_number', ''),

                # Medical info
                description=request.data.get('description', ''),
                side_effects=request.data.get('side_effects', ''),
                precautions=request.data.get('precautions', ''),

                # Status
                is_available=request.data.get('is_available', True),
                requires_prescription=request.data.get('requires_prescription', True)
            )

            print(f"✅ Medicine created: {medicine.name} (ID: {medicine.id})")

            return Response({
                'success': True,
                'message': 'Medicine created successfully',
                'medicine': {
                    'id': medicine.id,
                    'medicine_id': medicine.medicine_id,
                    'name': medicine.name,
                    'quantity': medicine.quantity,
                    'unit_price': float(medicine.unit_price)
                }
            }, status=201)

        except Exception as e:
            print(f"❌ Error creating medicine: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response({
                'success': False,
                'error': f'Failed to create medicine: {str(e)}'
            }, status=400)


class UpdateMedicineView(APIView):
    """Update medicine view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def put(self, request, medicine_id):
        """Update medicine"""
        try:
            print(f"\n=== UPDATE MEDICINE REQUEST ===")
            print(f"Medicine ID: {medicine_id}")
            print(f"Request data: {request.data}")

            # Get medicine
            try:
                medicine = Medicine.objects.get(id=medicine_id)
            except Medicine.DoesNotExist:
                return Response({
                    'success': False,
                    'error': 'Medicine not found'
                }, status=404)

            # Check if user has access to this medicine's pharmacy
            try:
                pharmacist = PharmacistProfile.objects.get(user=request.user)
                if medicine.pharmacy != pharmacist.pharmacy:
                    return Response({
                        'success': False,
                        'error': 'You do not have permission to update this medicine'
                    }, status=403)
            except PharmacistProfile.DoesNotExist:
                # Allow update for non-pharmacists (admin)
                if not request.user.is_staff:
                    return Response({
                        'success': False,
                        'error': 'Unauthorized'
                    }, status=403)

            # Update fields
            update_fields = [
                'name', 'generic_name', 'brand', 'category', 'strength',
                'form', 'specialization', 'quantity', 'unit_price',
                'reorder_level', 'expiry_date', 'batch_number',
                'description', 'side_effects', 'precautions',
                'is_available', 'requires_prescription'
            ]

            for field in update_fields:
                if field in request.data:
                    setattr(medicine, field, request.data[field])

            medicine.save()
            print(f"✅ Medicine updated: {medicine.name}")

            return Response({
                'success': True,
                'message': 'Medicine updated successfully',
                'medicine': {
                    'id': medicine.id,
                    'name': medicine.name,
                    'quantity': medicine.quantity,
                    'unit_price': float(medicine.unit_price),
                    'is_available': medicine.is_available
                }
            })

        except Exception as e:
            print(f"❌ Error updating medicine: {str(e)}")
            return Response({
                'success': False,
                'error': f'Failed to update medicine: {str(e)}'
            }, status=400)


class UpdatePrescriptionStatusView(APIView):
    """Update prescription status view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def put(self, request, prescription_id):
        """Update prescription status"""
        if not request.user.groups.filter(name='Pharmacist').exists():
            return Response({'error': 'Unauthorized'}, status=403)

        try:
            prescription = Prescription.objects.get(id=prescription_id)
            new_status = request.data.get('status')

            try:
                pharmacist = PharmacistProfile.objects.get(user=request.user)
                pharmacy = pharmacist.pharmacy
            except PharmacistProfile.DoesNotExist:
                pharmacy = Pharmacy.objects.filter(is_active=True).first()

            if not pharmacy or prescription.pharmacy != pharmacy:
                return Response({'error': 'Prescription not for your pharmacy'}, status=403)

            allowed_statuses = ['processing', 'ready_for_pickup', 'dispensed', 'cancelled']

            if new_status not in allowed_statuses:
                return Response({'error': f'Invalid status. Allowed: {", ".join(allowed_statuses)}'},
                                status=400)

            prescription.status = new_status

            if new_status == 'dispensed':
                prescription.dispensed_by = request.user
                prescription.dispensed_at = timezone.now()

                if prescription.medicines:
                    for medicine in prescription.medicines:
                        medicine['dispensed'] = True
                        medicine['dispensed_at'] = timezone.now().isoformat()
                    prescription.save()

            prescription.save()

            return Response({
                'message': f'Prescription status updated to {new_status}',
                'prescription': PrescriptionSerializer(prescription).data
            })

        except Prescription.DoesNotExist:
            return Response({'error': 'Prescription not found'}, status=404)


# =========================================================
# BILLING & PAYMENT VIEWS
# =========================================================

# In views.py - Update PatientBillsView

class PatientBillsView(APIView):
    """Patient bills view - UPDATED VERSION"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get patient bills with auto-creation of missing bills"""
        try:
            patient = get_object_or_404(PatientProfile, user=request.user)

            # STEP 1: Check and create missing bills
            created_count = create_missing_bills_for_patient(patient)

            if created_count > 0:
                print(f"✅ Created {created_count} missing bills for {patient.full_name}")

            # STEP 2: Get all bills
            bills = Billing.objects.filter(
                patient=patient
            ).select_related(
                'appointment', 'prescription', 'doctor',
                'appointment__doctor', 'prescription__doctor'
            ).order_by('-created_at')

            print(f"💰 Total bills found: {bills.count()}")

            # STEP 3: Prepare response data
            bills_data = []

            for bill in bills:
                try:
                    bill_data = {
                        'id': bill.id,
                        'billing_id': bill.billing_id,
                        'patient_id': patient.id,
                        'patient_name': patient.full_name,
                        'amount': float(bill.amount),
                        'total_amount': float(bill.total_amount),
                        'status': bill.status,
                        'billing_type': bill.billing_type,
                        'description': bill.description or f"Medical Bill - {bill.billing_type.title()}",
                        'issue_date': bill.issue_date,
                        'due_date': bill.due_date,
                        'paid_date': bill.paid_date,
                        'payment_method': bill.payment_method,
                        'created_at': bill.created_at,
                        'items': bill.items or [],
                        'can_pay': bill.status in ['pending', 'partially_paid'],
                        'is_overdue': bill.due_date and bill.due_date < date.today() and bill.status != 'paid'
                    }

                    # Add appointment details if exists
                    if bill.appointment:
                        bill_data['appointment'] = {
                            'id': bill.appointment.id,
                            'appointment_id': bill.appointment.appointment_id,
                            'date': bill.appointment.appointment_date,
                            'time': bill.appointment.appointment_time.strftime(
                                '%I:%M %p') if bill.appointment.appointment_time else '',
                            'doctor_name': bill.appointment.doctor.full_name if bill.appointment.doctor else 'Unknown',
                            'specialization': bill.appointment.doctor.specialization if bill.appointment.doctor else None,
                            'status': bill.appointment.status,
                            'reason': bill.appointment.reason,
                        }
                        bill_data['appointment_id'] = bill.appointment.id
                        bill_data['is_appointment_bill'] = True

                    # Add prescription details if exists
                    if bill.prescription:
                        medicines_list = ensure_medicines_list(bill.prescription.medicines)
                        bill_data['prescription'] = {
                            'id': bill.prescription.id,
                            'prescription_id': bill.prescription.prescription_id,
                            'date': bill.prescription.prescribed_date,
                            'doctor_name': bill.prescription.doctor.full_name if bill.prescription.doctor else 'Unknown',
                            'diagnosis': bill.prescription.diagnosis,
                            'total_medicines': len(medicines_list),
                            'medicines': medicines_list,
                            'status': bill.prescription.status,
                            'total_amount': float(
                                bill.prescription.total_amount) if bill.prescription.total_amount else 0
                        }
                        bill_data['prescription_id'] = bill.prescription.id
                        bill_data['is_prescription_bill'] = True

                    # Add doctor info
                    if bill.doctor:
                        bill_data['doctor_info'] = {
                            'id': bill.doctor.id,
                            'name': bill.doctor.full_name,
                            'specialization': bill.doctor.specialization
                        }

                    bills_data.append(bill_data)

                except Exception as e:
                    print(f"⚠️ Error processing bill {bill.id}: {e}")
                    continue

            # STEP 4: Return response
            appointment_bills = len([b for b in bills_data if b.get('is_appointment_bill')])
            prescription_bills = len([b for b in bills_data if b.get('is_prescription_bill')])
            pending_bills = len([b for b in bills_data if b['status'] == 'pending'])
            paid_bills = len([b for b in bills_data if b['status'] == 'paid'])

            return Response({
                'success': True,
                'count': len(bills_data),
                'created_missing_bills': created_count,
                'bills': bills_data,
                'summary': {
                    'total': len(bills_data),
                    'prescription': prescription_bills,
                    'appointment': appointment_bills,
                    'pending': pending_bills,
                    'paid': paid_bills,
                    'overdue': len([b for b in bills_data if b.get('is_overdue')])
                }
            })

        except Exception as e:
            print(f"❌ Error in PatientBillsView: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response({
                'success': False,
                'error': str(e),
                'bills': [],
                'summary': {
                    'total': 0,
                    'prescription': 0,
                    'appointment': 0,
                    'pending': 0,
                    'paid': 0,
                    'overdue': 0
                }
            }, status=200)


# In views.py - Add this diagnostic view

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def debug_bills_creation(request):
    """Debug endpoint to check and create missing bills"""
    try:
        patient = get_object_or_404(PatientProfile, user=request.user)

        # Get current counts
        total_bills = Billing.objects.filter(patient=patient).count()
        appointment_bills = Billing.objects.filter(patient=patient, appointment__isnull=False).count()
        prescription_bills = Billing.objects.filter(patient=patient, prescription__isnull=False).count()

        # Check for missing bills
        appointments = Appointment.objects.filter(patient=patient, status__in=['Scheduled', 'Confirmed', 'Completed'])
        prescriptions = Prescription.objects.filter(patient=patient, total_amount__gt=0)

        appointments_without_bills = []
        for appt in appointments:
            if not Billing.objects.filter(patient=patient, appointment=appt).exists():
                appointments_without_bills.append({
                    'id': appt.id,
                    'appointment_id': appt.appointment_id,
                    'date': appt.appointment_date,
                    'doctor': appt.doctor.full_name if appt.doctor else 'Unknown',
                    'fee': float(
                        appt.doctor.consultation_fee) if appt.doctor and appt.doctor.consultation_fee else 500.00
                })

        prescriptions_without_bills = []
        for pres in prescriptions:
            if not Billing.objects.filter(patient=patient, prescription=pres).exists():
                prescriptions_without_bills.append({
                    'id': pres.id,
                    'prescription_id': pres.prescription_id,
                    'date': pres.prescribed_date,
                    'doctor': pres.doctor.full_name if pres.doctor else 'Unknown',
                    'amount': float(pres.total_amount) if pres.total_amount else 0
                })

        # Create missing bills if requested
        create_bills = request.GET.get('create', 'false').lower() == 'true'
        created_count = 0

        if create_bills:
            created_count = create_missing_bills_for_patient(patient)

        return Response({
            'success': True,
            'patient': patient.full_name,
            'current_bills': {
                'total': total_bills,
                'appointment_bills': appointment_bills,
                'prescription_bills': prescription_bills
            },
            'missing_bills': {
                'appointments': appointments_without_bills,
                'prescriptions': prescriptions_without_bills,
                'total_missing': len(appointments_without_bills) + len(prescriptions_without_bills)
            },
            'created_bills': created_count if create_bills else 0,
            'action_needed': len(appointments_without_bills) > 0 or len(prescriptions_without_bills) > 0,
            'create_url': f'/api/debug-bills-creation/?create=true' if not create_bills else None
        })

    except Exception as e:
        return Response({
            'success': False,
            'error': str(e)
        }, status=500)



class CreateBillingPaymentIntentView(APIView):
    """Create payment intent view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, billing_id):
        """Create payment intent"""
        try:
            print(f"🔍 Creating payment intent for: {billing_id}")

            billing = None

            try:
                billing = Billing.objects.get(billing_id=billing_id)
                print(f"✅ Found by UUID billing_id: {billing.billing_id}")
            except Billing.DoesNotExist:
                try:
                    numeric_id = int(billing_id)
                    billing = Billing.objects.get(id=numeric_id)
                    print(f"✅ Found by numeric ID: {billing.id}, UUID: {billing.billing_id}")
                except (ValueError, Billing.DoesNotExist):
                    print(f"❌ Bill not found with ID/UUID: {billing_id}")
                    return Response({
                        'success': False,
                        'error': 'Bill not found',
                        'debug': f'No billing found with ID: {billing_id}'
                    }, status=404)

            try:
                patient = PatientProfile.objects.get(user=request.user)
                if billing.patient != patient:
                    print(f"❌ Patient mismatch. Patient ID: {patient.id}, Bill Patient ID: {billing.patient.id}")
                    return Response({
                        'success': False,
                        'error': 'Unauthorized - This bill does not belong to you'
                    }, status=403)
            except PatientProfile.DoesNotExist:
                return Response({
                    'success': False,
                    'error': 'Patient profile not found'
                }, status=404)

            if billing.status == 'paid':
                return Response({
                    'success': False,
                    'error': 'Bill is already paid',
                    'billing_id': billing.billing_id,
                    'status': billing.status
                }, status=400)

            if not billing.patient.stripe_customer_id:
                try:
                    stripe_customer = stripe.Customer.create(
                        email=billing.patient.user.email,
                        name=billing.patient.full_name,
                        metadata={
                            'patient_id': str(billing.patient.id),
                            'patient_user_id': str(billing.patient.user.id)
                        }
                    )
                    billing.patient.stripe_customer_id = stripe_customer.id
                    billing.patient.save()
                    print(f"✅ Created Stripe customer: {stripe_customer.id}")
                except Exception as e:
                    print(f"❌ Error creating Stripe customer: {e}")
                    return Response({
                        'success': False,
                        'error': f'Failed to create payment customer: {str(e)}'
                    }, status=400)

            try:
                amount_in_paise = int(float(billing.total_amount) * 100)
                print(f"💰 Amount: {billing.total_amount} INR -> {amount_in_paise} paise")

                description = billing.description or "Medical Services"

                payment_intent = stripe.PaymentIntent.create(
                    amount=amount_in_paise,
                    currency='inr',
                    customer=billing.patient.stripe_customer_id,
                    description=description,
                    metadata={
                        'billing_id': str(billing.id),
                        'billing_uuid': billing.billing_id,
                        'billing_type': billing.billing_type,
                        'patient_id': str(billing.patient.id),
                        'patient_name': billing.patient.full_name
                    },
                    automatic_payment_methods={
                        'enabled': True,
                        'allow_redirects': 'never'
                    }
                )

                print(f"✅ Payment intent created: {payment_intent.id}")

            except Exception as stripe_error:
                print(f"❌ Stripe API error: {stripe_error}")
                return Response({
                    'success': False,
                    'error': f'Payment service error: {str(stripe_error)}'
                }, status=400)

            billing.stripe_payment_intent_id = payment_intent.id
            billing.stripe_customer_id = billing.patient.stripe_customer_id
            billing.stripe_payment_status = payment_intent.status
            billing.save()

            return Response({
                'success': True,
                'client_secret': payment_intent.client_secret,
                'payment_intent_id': payment_intent.id,
                'amount': float(billing.total_amount),
                'billing_id': billing.billing_id,
                'billing_numeric_id': billing.id,
                'description': description,
                'currency': 'inr',
                'status': payment_intent.status
            })

        except Exception as e:
            print(f"❌ Unexpected error in CreateBillingPaymentIntentView: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response({
                'success': False,
                'error': f'Internal server error: {str(e)}',
                'debug_info': str(e)
            }, status=500)


class ConfirmBillingPaymentView(APIView):
    """Confirm billing payment view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, billing_id):
        """Confirm payment"""
        try:
            print(f"🔍 Confirm payment called for billing_id: {billing_id}")
            print(f"User: {request.user.username}")
            print(f"Request data: {request.data}")

            try:
                billing = Billing.objects.get(billing_id=billing_id)
            except Billing.DoesNotExist:
                try:
                    billing = Billing.objects.get(id=billing_id)
                except Billing.DoesNotExist:
                    return Response({'error': 'Bill not found'}, status=404)

            patient = get_object_or_404(PatientProfile, user=request.user)
            if billing.patient != patient:
                return Response({'error': 'Unauthorized'}, status=403)

            payment_intent_id = request.data.get('payment_intent_id')
            if not payment_intent_id and billing.stripe_payment_intent_id:
                payment_intent_id = billing.stripe_payment_intent_id

            if not payment_intent_id:
                return Response({'error': 'Payment intent ID is required'}, status=400)

            print(f"🔍 Using payment intent ID: {payment_intent_id}")
            print(f"🔍 Current billing status: {billing.status}")
            print(f"🔍 Billing amount: {billing.total_amount}")

            try:
                payment_intent = stripe.PaymentIntent.retrieve(payment_intent_id)
                print(f"🔍 Stripe payment intent status: {payment_intent.status}")
                print(f"🔍 Stripe payment intent amount: {payment_intent.amount}")
            except Exception as stripe_error:
                print(f"❌ Stripe verification error: {stripe_error}")
                pass

            billing.status = 'paid'
            billing.payment_method = 'stripe'
            billing.paid_date = timezone.now().date()

            billing.stripe_payment_intent_id = payment_intent_id
            billing.stripe_payment_status = 'succeeded'

            try:
                if hasattr(payment_intent, 'charges') and payment_intent.charges.data:
                    charge = payment_intent.charges.data[0]
                    billing.stripe_receipt_url = charge.receipt_url
                    print(f"✅ Receipt URL: {charge.receipt_url}")
            except:
                pass

            billing.save()
            print(f"✅ Billing {billing.billing_id} marked as paid")

            if billing.appointment:
                try:
                    billing.appointment.status = 'Completed'
                    billing.appointment.save()
                    print(f"✅ Appointment {billing.appointment.id} marked as Completed")

                    if billing.appointment.notes:
                        billing.appointment.notes += f"\n[Payment completed on {timezone.now().date()} via Stripe]"
                    else:
                        billing.appointment.notes = f"Payment completed on {timezone.now().date()} via Stripe"
                    billing.appointment.save()
                except Exception as appt_error:
                    print(f"⚠️ Error updating appointment: {appt_error}")

            if billing.prescription:
                try:
                    billing.prescription.status = 'completed'
                    billing.prescription.save()
                    print(f"✅ Prescription {billing.prescription.prescription_id} marked as completed")
                except Exception as pres_error:
                    print(f"⚠️ Error updating prescription: {pres_error}")

            response_data = {
                'success': True,
                'message': 'Payment confirmed successfully',
                'billing': {
                    'billing_id': billing.billing_id,
                    'status': billing.status,
                    'payment_method': billing.payment_method,
                    'paid_date': billing.paid_date,
                    'total_amount': float(billing.total_amount),
                    'description': billing.description
                },
                'receipt_url': billing.stripe_receipt_url,
                'appointment_updated': billing.appointment is not None,
                'prescription_updated': billing.prescription is not None
            }

            print(f"✅ Payment confirmation completed successfully")
            print(f"✅ Response data: {response_data}")

            return Response(response_data)

        except Exception as e:
            print(f"❌ Error confirming payment: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response({
                'error': f'Payment confirmation failed: {str(e)}',
                'debug_info': str(e)
            }, status=400)


# =========================================================
# ADMIN VIEWS
# =========================================================

class AdminUsersView(APIView):
    """Admin users view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all users"""
        if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
            return Response({'error': 'Unauthorized'}, status=403)

        users = User.objects.all().order_by('-date_joined')
        serializer = UserSerializer(users, many=True)
        return Response(serializer.data)


class AdminDoctorsView(APIView):
    """Admin doctors view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all doctors"""
        if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
            return Response({'error': 'Unauthorized'}, status=403)

        doctors = DoctorProfile.objects.all().select_related('user', 'department')
        serializer = DoctorProfileSerializer(doctors, many=True)  # Or AdminDoctorProfileSerializer
        return Response(serializer.data)

class AdminPatientsView(APIView):
    """Admin patients view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all patients"""
        if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
            return Response({'error': 'Unauthorized'}, status=403)

        patients = PatientProfile.objects.all()
        serializer = PatientProfileSerializer(patients, many=True)
        return Response(serializer.data)


class AdminAppointmentsView(APIView):
    """Admin appointments view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all appointments"""
        if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
            return Response({'error': 'Unauthorized'}, status=403)

        appointments = Appointment.objects.all().order_by('-appointment_date', '-appointment_time')
        return Response(AppointmentSerializer(appointments, many=True).data)


class AdminPrescriptionsView(APIView):
    """Admin prescriptions view"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all prescriptions"""
        try:
            user = request.user

            if not (user.is_superuser or user.is_staff or user.groups.filter(name='Admin').exists()):
                return Response(
                    {"error": "You do not have permission to view prescriptions"},
                    status=status.HTTP_403_FORBIDDEN
                )

            status_filter = request.query_params.get('status', '')
            search = request.query_params.get('search', '')
            page = int(request.query_params.get('page', 1))
            limit = int(request.query_params.get('limit', 10))
            offset = (page - 1) * limit

            prescriptions = Prescription.objects.select_related(
                'patient', 'patient__user',
                'doctor', 'doctor__user',
                'pharmacy'
            ).all().order_by('-created_at')

            if status_filter:
                prescriptions = prescriptions.filter(status__iexact=status_filter)
            if search:
                prescriptions = prescriptions.filter(
                    Q(prescription_id__icontains=search) |
                    Q(patient__full_name__icontains=search) |
                    Q(doctor__full_name__icontains=search) |
                    Q(diagnosis__icontains=search)
                )

            total_count = prescriptions.count()
            paginated_prescriptions = prescriptions[offset:offset + limit]

            prescription_data = []
            for prescription in paginated_prescriptions:
                patient_info = None
                if prescription.patient:
                    patient_info = {
                        'id': prescription.patient.id,
                        'full_name': prescription.patient.full_name,
                        'patient_id': prescription.patient.patient_id,
                        'gender': prescription.patient.gender,
                        'age': prescription.patient.age if prescription.patient.date_of_birth else None,
                    }

                doctor_info = None
                if prescription.doctor:
                    doctor_info = {
                        'id': prescription.doctor.id,
                        'full_name': prescription.doctor.full_name,
                        'specialization': prescription.doctor.specialization,
                    }

                pharmacy_info = None
                if prescription.pharmacy:
                    pharmacy_info = {
                        'id': prescription.pharmacy.id,
                        'name': prescription.pharmacy.name,
                        'location': prescription.pharmacy.location,
                    }

                # FIX: Use utility function to ensure medicines is always an array
                medicines_list = ensure_medicines_list(prescription.medicines)

                medicine_summary = []
                total_medicine_price = 0

                for med in medicines_list:
                    if isinstance(med, dict):
                        med_name = med.get('medicine_name', 'Unknown Medicine')
                        dosage = med.get('dosage', '')
                        frequency = med.get('frequency_display', '')
                        quantity = med.get('quantity', 0)
                        unit_price = float(med.get('unit_price', 0))
                        total_price = float(med.get('total_price', 0))

                        medicine_summary.append({
                            'name': med_name,
                            'dosage': dosage,
                            'frequency': frequency,
                            'quantity': quantity,
                            'unit_price': unit_price,
                            'total_price': total_price,
                        })

                        total_medicine_price += total_price
                    else:
                        # Handle non-dict medicine entries
                        medicine_summary.append({
                            'name': str(med),
                            'dosage': '',
                            'frequency': '',
                            'quantity': 0,
                            'unit_price': 0,
                            'total_price': 0,
                        })

                prescription_dict = {
                    'id': prescription.id,
                    'prescription_id': prescription.prescription_id,
                    'patient': patient_info,
                    'doctor': doctor_info,
                    'pharmacy': pharmacy_info,
                    'diagnosis': prescription.diagnosis or 'No diagnosis provided',
                    'instructions': prescription.instructions,
                    'notes': prescription.notes,
                    'medicines': medicines_list,
                    'medicine_summary': medicine_summary,
                    'total_quantity': prescription.total_quantity,
                    'total_amount': float(
                        prescription.total_amount) if prescription.total_amount else total_medicine_price,
                    'total_medicines': prescription.total_medicines,
                    'total_days': prescription.total_days,
                    'total_dosage_units': prescription.total_dosage_units,
                    'status': prescription.status,
                    'prescribed_date': prescription.prescribed_date,
                    'valid_until': prescription.valid_until,
                    'next_followup': prescription.next_followup,
                    'sent_to_pharmacy_at': prescription.sent_to_pharmacy_at,
                    'dispensed_at': prescription.dispensed_at,
                    'payment_status': prescription.payment_status,
                    'created_at': prescription.created_at,
                    'updated_at': prescription.updated_at,
                }

                prescription_data.append(prescription_dict)

            return Response({
                'prescriptions': prescription_data,
                'count': total_count,
                'page': page,
                'limit': limit,
                'total_pages': (total_count + limit - 1) // limit,
            })

        except Exception as e:
            print(f"Error in AdminPrescriptionsView: {str(e)}")
            return Response(
                {"error": "Failed to fetch prescriptions", "detail": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class AdminBillsView(APIView):
    """Admin bills view"""
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        """Get all bills"""
        try:
            status_filter = request.query_params.get('status', '')
            type_filter = request.query_params.get('type', '')
            search = request.query_params.get('search', '')

            bills = Billing.objects.select_related(
                'patient', 'patient__user',
                'appointment', 'appointment__doctor',
                'prescription', 'doctor'
            ).all().order_by('-created_at')

            if status_filter:
                bills = bills.filter(status__iexact=status_filter)
            if type_filter:
                bills = bills.filter(billing_type__iexact=type_filter)
            if search:
                bills = bills.filter(
                    Q(billing_id__icontains=search) |
                    Q(patient__full_name__icontains=search) |
                    Q(description__icontains=search) |
                    Q(patient__user__username__icontains=search) |
                    Q(patient__user__email__icontains=search)
                )

            total_count = bills.count()

            page = int(request.query_params.get('page', 1))
            limit = int(request.query_params.get('limit', 10))
            offset = (page - 1) * limit

            paginated_bills = bills[offset:offset + limit]

            bill_data = []
            for bill in paginated_bills:
                patient_info = {}
                if bill.patient:
                    patient_info = {
                        'id': bill.patient.id,
                        'full_name': bill.patient.full_name,
                        'patient_id': bill.patient.patient_id,
                        'email': bill.patient.user.email if bill.patient.user else None,
                        'contact_number': bill.patient.contact_number,
                    }

                doctor_info = None
                if bill.doctor:
                    doctor_info = {
                        'id': bill.doctor.id,
                        'full_name': bill.doctor.full_name,
                        'specialization': bill.doctor.specialization,
                    }
                elif bill.appointment and bill.appointment.doctor:
                    doctor_info = {
                        'id': bill.appointment.doctor.id,
                        'full_name': bill.appointment.doctor.full_name,
                        'specialization': bill.appointment.doctor.specialization,
                    }
                elif bill.prescription and bill.prescription.doctor:
                    doctor_info = {
                        'id': bill.prescription.doctor.id,
                        'full_name': bill.prescription.doctor.full_name,
                        'specialization': bill.prescription.doctor.specialization,
                    }

                bill_dict = {
                    'id': bill.id,
                    'billing_id': bill.billing_id,
                    'patient': patient_info,
                    'doctor': doctor_info,
                    'billing_type': bill.billing_type,
                    'amount': float(bill.amount),
                    'tax': float(bill.tax),
                    'discount': float(bill.discount),
                    'total_amount': float(bill.total_amount),
                    'status': bill.status,
                    'payment_method': bill.payment_method,
                    'paid_date': bill.paid_date,
                    'issue_date': bill.issue_date,
                    'due_date': bill.due_date,
                    'description': bill.description,
                    'items': bill.items or [],
                    'stripe_payment_info': {
                        'payment_intent_id': bill.stripe_payment_intent_id,
                        'payment_status': bill.stripe_payment_status,
                        'receipt_url': bill.stripe_receipt_url,
                    },
                    'created_at': bill.created_at,
                    'updated_at': bill.updated_at,
                }

                if bill.appointment:
                    bill_dict['appointment'] = {
                        'id': bill.appointment.id,
                        'appointment_id': bill.appointment.appointment_id,
                        'date': bill.appointment.appointment_date,
                        'time': bill.appointment.appointment_time.strftime(
                            '%H:%M') if bill.appointment.appointment_time else None,
                    }

                if bill.prescription:
                    bill_dict['prescription'] = {
                        'id': bill.prescription.id,
                        'prescription_id': bill.prescription.prescription_id,
                        'diagnosis': bill.prescription.diagnosis,
                        'total_medicines': bill.prescription.total_medicines,
                        'total_amount': float(bill.prescription.total_amount) if bill.prescription.total_amount else 0,
                    }

                bill_data.append(bill_dict)

            return Response({
                'success': True,
                'bills': bill_data,
                'pagination': {
                    'page': page,
                    'limit': limit,
                    'total': total_count,
                    'pages': (total_count + limit - 1) // limit,
                },
                'summary': {
                    'total_bills': total_count,
                    'total_amount': float(Billing.objects.aggregate(total=Sum('total_amount'))['total'] or 0),
                    'paid_bills': bills.filter(status='paid').count(),
                    'pending_bills': bills.filter(status='pending').count(),
                }
            })

        except Exception as e:
            print(f"Error in AdminBillsView: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# =========================================================
# VIEWSETS
# =========================================================

class DoctorProfileViewSet(viewsets.ModelViewSet):
    """Doctor profile viewset"""
    queryset = DoctorProfile.objects.all()
    serializer_class = DoctorProfileSerializer
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.groups.filter(name='Doctor').exists():
            return DoctorProfile.objects.filter(user=user)
        return DoctorProfile.objects.filter(is_available=True)


class PatientProfileViewSet(viewsets.ModelViewSet):
    """Patient profile viewset"""
    queryset = PatientProfile.objects.all()
    serializer_class = PatientProfileSerializer
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.groups.filter(name='Patient').exists():
            return PatientProfile.objects.filter(user=user)
        return PatientProfile.objects.all()


class AppointmentViewSet(viewsets.ModelViewSet):
    """Appointment viewset"""
    queryset = Appointment.objects.select_related(
        'patient', 'patient__user',
        'doctor', 'doctor__user'
    ).all()
    serializer_class = AppointmentSerializer
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user

        if user.groups.filter(name='Patient').exists():
            patient = get_object_or_404(PatientProfile, user=user)
            return Appointment.objects.select_related(
                'patient', 'patient__user',
                'doctor', 'doctor__user'
            ).filter(patient=patient)

        if user.groups.filter(name='Doctor').exists():
            doctor = get_object_or_404(DoctorProfile, user=user)
            return Appointment.objects.select_related(
                'patient', 'patient__user',
                'doctor', 'doctor__user'
            ).filter(doctor=doctor)

        return Appointment.objects.select_related(
            'patient', 'patient__user',
            'doctor', 'doctor__user'
        ).all()


class MedicalRecordViewSet(viewsets.ModelViewSet):
    """Medical record viewset"""
    queryset = MedicalRecord.objects.all()
    serializer_class = MedicalRecordSerializer
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.groups.filter(name='Patient').exists():
            patient = get_object_or_404(PatientProfile, user=user)
            return MedicalRecord.objects.filter(patient=patient)
        elif user.groups.filter(name='Doctor').exists():
            doctor = get_object_or_404(DoctorProfile, user=user)
            return MedicalRecord.objects.filter(doctor=doctor)
        return MedicalRecord.objects.all()


class PrescriptionViewSet(viewsets.ModelViewSet):
    """Prescription viewset"""
    queryset = Prescription.objects.all()
    serializer_class = PrescriptionSerializer
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.groups.filter(name='Patient').exists():
            patient = get_object_or_404(PatientProfile, user=user)
            return Prescription.objects.filter(patient=patient)
        elif user.groups.filter(name='Doctor').exists():
            doctor = get_object_or_404(DoctorProfile, user=user)
            return Prescription.objects.filter(doctor=doctor)
        elif user.groups.filter(name='Pharmacist').exists():
            try:
                pharmacist = PharmacistProfile.objects.get(user=user)
                return Prescription.objects.filter(pharmacy=pharmacist.pharmacy)
            except PharmacistProfile.DoesNotExist:
                return Prescription.objects.all()
        return Prescription.objects.all()

    def update(self, request, *args, **kwargs):
        """Custom update method for prescriptions"""
        try:
            instance = self.get_object()

            # Check if user is the doctor who created the prescription
            if request.user.groups.filter(name='Doctor').exists():
                doctor = get_object_or_404(DoctorProfile, user=request.user)
                if instance.doctor != doctor:
                    return Response(
                        {'error': 'You can only update your own prescriptions'},
                        status=status.HTTP_403_FORBIDDEN
                    )

            # Update the prescription
            serializer = self.get_serializer(instance, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            self.perform_update(serializer)

            return Response({
                'success': True,
                'message': 'Prescription updated successfully',
                'prescription': serializer.data
            })

        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_400_BAD_REQUEST)


# =========================================================
# DEPARTMENT VIEWSET (MISSING FROM YOUR VIEWS)
# =========================================================
# department/views.py
class DepartmentViewSet(viewsets.ModelViewSet):
    """Department viewset"""
    queryset = Department.objects.all()
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = None


    def get_serializer_class(self):
        """Use different serializers for different actions"""
        if self.action == 'retrieve':
            return DepartmentDetailSerializer
        return DepartmentSerializer

    def get_permissions(self):
        """Set permissions based on action"""
        if self.action in ['create', 'update', 'partial_update', 'destroy']:
            return [IsAuthenticated(), IsAdminUser()]
        return [IsAuthenticated()]

    def get_queryset(self):
        """Filter departments with doctor counts"""
        queryset = Department.objects.all()

        # Add search functionality

        search = self.request.GET.get('search', '')
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) |
                Q(description__icontains=search)
            )

        page_size = self.request.GET.get('page_size')
        if page_size:
            self.pagination_class.page_size = int(page_size)

        return queryset.order_by('name')

        # Filter by active status
        is_active = self.request.GET.get('is_active')
        if is_active is not None:
            queryset = queryset.filter(is_active=is_active.lower() == 'true')

        return queryset.order_by('name')

    def retrieve(self, request, *args, **kwargs):
        """Get single department with doctors"""
        instance = self.get_object()

        # Update department statistics before returning
        instance.update_statistics()

        serializer = self.get_serializer(instance)
        return Response(serializer.data)

    @action(detail=True, methods=['get'])
    def doctors(self, request, pk=None):
        """Get all doctors in a department"""
        department = self.get_object()

        # Get doctors directly linked to department
        linked_doctors = department.doctors.all()

        # Also get doctors by specialization if none linked
        doctors = linked_doctors
        if linked_doctors.count() == 0:
            from core.models import DoctorProfile
            doctors = DoctorProfile.objects.filter(specialization=department.name)

        from core.serializers import DoctorProfileSerializer
        serializer = DoctorProfileSerializer(doctors, many=True)
        return Response({
            'department': department.name,
            'doctor_count': doctors.count(),
            'doctors': serializer.data
        })

    @action(detail=True, methods=['get'])
    def statistics(self, request, pk=None):
        """Get department statistics"""
        department = self.get_object()
        department.update_statistics()

        return Response({
            'department': department.name,
            'total_doctors': department.total_doctors,
            'total_staff': department.total_staff,
            'total_beds': department.total_beds,
            'available_beds': department.available_beds,
            'active_doctors_count': department.doctors.filter(is_active=True).count(),
            'available_doctors_count': department.doctors.filter(is_available=True).count()
        })



@api_view(['POST'])
@permission_classes([IsAdminUser])
def link_doctors_to_departments(request):
    """Manual endpoint to link all doctors to departments"""
    results = []

    for doctor in DoctorProfile.objects.all():
        if not doctor.department and doctor.specialization:
            try:
                # Try to find matching department
                department = Department.objects.filter(name=doctor.specialization).first()

                if department:
                    doctor.department = department
                    doctor.save()
                    results.append({
                        'doctor': doctor.full_name,
                        'specialization': doctor.specialization,
                        'department': department.name,
                        'status': 'linked'
                    })
                else:
                    results.append({
                        'doctor': doctor.full_name,
                        'specialization': doctor.specialization,
                        'department': None,
                        'status': 'no_department_found'
                    })
            except Exception as e:
                results.append({
                    'doctor': doctor.full_name,
                    'error': str(e),
                    'status': 'error'
                })

    return Response({
        'total_processed': len(results),
        'results': results
    })

# =========================================================
# DEBUG VIEWS
# =========================================================

class DebugUserInfoView(APIView):
    """Debug user info view"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get debug user info"""
        user = request.user
        response_data = {
            'user_id': user.id,
            'username': user.username,
            'email': user.email,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'is_superuser': user.is_superuser,
            'is_staff': user.is_staff,
            'is_active': user.is_active,
            'date_joined': user.date_joined,
            'last_login': user.last_login,
            'groups': [group.name for group in user.groups.all()],
            'user_permissions': [perm.codename for perm in user.user_permissions.all()],
            'has_patient_profile': hasattr(user, 'patient_profile'),
            'has_doctor_profile': hasattr(user, 'doctor_profile'),
            'has_pharmacist_profile': hasattr(user, 'pharmacist_profile'),
            'has_staff_profile': hasattr(user, 'staff_profile'),
        }
        return Response(response_data)


class DebugBillsCheckView(APIView):
    """Debug bills check view"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Check bills"""
        try:
            total_bills = Billing.objects.count()
            sample_bills = Billing.objects.select_related('patient', 'patient__user')[:5]

            sample_data = []
            for bill in sample_bills:
                sample_data.append({
                    'id': bill.id,
                    'billing_id': bill.billing_id,
                    'patient': bill.patient.full_name if bill.patient else 'No patient',
                    'amount': float(bill.amount),
                    'status': bill.status,
                    'created_at': bill.created_at,
                })

            return Response({
                'total_bills_in_database': total_bills,
                'sample_bills': sample_data,
                'database_info': {
                    'model': 'Billing',
                    'fields': [f.name for f in Billing._meta.fields]
                }
            })

        except Exception as e:
            return Response({
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# =========================================================
# STRIPE WEBHOOK
# =========================================================

class StripeBillingWebhookView(APIView):
    """Stripe webhook view"""
    permission_classes = [AllowAny]

    def post(self, request):
        """Handle stripe webhook"""
        payload = request.body
        sig_header = request.META.get('HTTP_STRIPE_SIGNATURE')

        try:
            event = stripe.Webhook.construct_event(
                payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
            )
        except ValueError as e:
            return Response({'error': 'Invalid payload'}, status=400)
        except stripe.error.SignatureVerificationError as e:
            return Response({'error': 'Invalid signature'}, status=400)

        if event['type'] == 'payment_intent.succeeded':
            payment_intent = event['data']['object']

            try:
                billing = Billing.objects.get(stripe_payment_intent_id=payment_intent['id'])
                billing.stripe_payment_status = 'succeeded'
                billing.status = 'paid'
                billing.payment_method = 'stripe'
                billing.paid_date = timezone.now().date()

                if payment_intent.get('charges') and payment_intent['charges']['data']:
                    charge = payment_intent['charges']['data'][0]
                    billing.stripe_receipt_url = charge.get('receipt_url')

                billing.save()

                if billing.appointment:
                    billing.appointment.payment_status = 'paid'
                    billing.appointment.save()

                if billing.prescription:
                    billing.prescription.payment_status = 'paid'
                    billing.prescription.save()

            except Billing.DoesNotExist:
                pass

        elif event['type'] == 'payment_intent.payment_failed':
            payment_intent = event['data']['object']

            try:
                billing = Billing.objects.get(stripe_payment_intent_id=payment_intent['id'])
                billing.stripe_payment_status = 'failed'
                billing.save()
            except Billing.DoesNotExist:
                pass

        return Response({'success': True})


class MedicineListView(APIView):
    """Get all medicines (for doctor dashboard)"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all medicines for doctor dashboard"""
        try:
            # Get all medicines
            medicines = Medicine.objects.filter(is_available=True)

            # Get parameters for filtering
            specialization = request.GET.get('specialization', '')
            search = request.GET.get('search', '')
            category = request.GET.get('category', '')

            # Apply filters
            if specialization:
                medicines = medicines.filter(specialization=specialization)

            if search:
                medicines = medicines.filter(
                    Q(name__icontains=search) |
                    Q(generic_name__icontains=search)
                )

            if category:
                medicines = medicines.filter(category=category)

            # Order by name
            medicines = medicines.order_by('name')

            # Prepare response data
            medicines_data = []
            for medicine in medicines:
                medicines_data.append({
                    'id': medicine.id,
                    'medicine_id': medicine.medicine_id,
                    'name': medicine.name,
                    'generic_name': medicine.generic_name or '',
                    'brand': medicine.brand or '',
                    'category': medicine.category,
                    'strength': medicine.strength,
                    'form': medicine.form or '',
                    'specialization': medicine.specialization,

                    # Inventory info
                    'quantity': medicine.quantity,
                    'unit_price': float(medicine.unit_price),
                    'reorder_level': medicine.reorder_level,
                    'expiry_date': medicine.expiry_date,

                    # Medical info
                    'description': medicine.description or '',
                    'side_effects': medicine.side_effects or '',
                    'precautions': medicine.precautions or '',

                    # Status
                    'is_available': medicine.is_available,
                    'requires_prescription': medicine.requires_prescription,

                    # Pharmacy info
                    'pharmacy_id': medicine.pharmacy.id if medicine.pharmacy else None,
                    'pharmacy_name': medicine.pharmacy.name if medicine.pharmacy else 'Unknown Pharmacy'
                })

            return Response({
                'success': True,
                'count': len(medicines_data),
                'medicines': medicines_data
            })

        except Exception as e:
            logger.error(f"Error in MedicineListView: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)




@api_view(['POST'])
@permission_classes([IsAuthenticated])
def test_appointment_create(request):
    """Simple test endpoint for appointment creation"""
    print("=== TEST APPOINTMENT CREATE ===")
    print(f"User: {request.user} (ID: {request.user.id})")
    print(f"User type: {request.user.user_type if hasattr(request.user, 'user_type') else 'N/A'}")
    print(f"Request data: {request.data}")

    # Check if user has a patient profile
    try:
        patient_profile = request.user.patientprofile
        print(f"Patient profile found: {patient_profile.id}")
    except:
        print("No patient profile found for user")
        return Response({
            "error": "User does not have a patient profile",
            "user_id": request.user.id,
            "username": request.user.username
        }, status=400)

    # Check required fields
    required_fields = ['doctor', 'appointment_date', 'appointment_time', 'reason']
    missing_fields = [field for field in required_fields if field not in request.data]

    if missing_fields:
        return Response({
            "error": "Missing required fields",
            "missing_fields": missing_fields,
            "received_data": request.data
        }, status=400)

    # Simulate success
    return Response({
        "message": "Test appointment would be created",
        "user": {
            "id": request.user.id,
            "username": request.user.username,
            "has_patient_profile": hasattr(request.user, 'patientprofile')
        },
        "data": request.data,
        "patient_id": patient_profile.id if hasattr(request.user, 'patientprofile') else None
    }, status=200)


class DoctorPatientMedicalRecordsView(APIView):
    permission_classes = [IsAuthenticated, IsDoctor]

    def get(self, request, patient_id):
        try:
            patient = PatientProfile.objects.get(id=patient_id)
            medical_records = MedicalRecord.objects.filter(patient=patient).order_by('-date')

            records_data = []
            for record in medical_records:
                records_data.append({
                    'id': record.id,
                    'title': record.title,
                    'date': record.date,
                    'findings': record.findings,
                    'recommendations': record.recommendations,
                    'doctor_name': record.doctor.full_name if record.doctor else 'Unknown',
                    'description': record.description
                })

            return Response({
                'success': True,
                'records': records_data,
                'count': len(records_data)
            }, status=200)

        except PatientProfile.DoesNotExist:
            return Response({
                'success': False,
                'error': 'Patient not found'
            }, status=404)
        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


class CompleteAppointmentView(APIView):
    """Complete appointment view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def put(self, request, appointment_id):
        """Complete appointment"""
        try:
            doctor = get_object_or_404(DoctorProfile, user=request.user)
            appointment = get_object_or_404(Appointment, id=appointment_id, doctor=doctor)

            if appointment.status != 'Completed':
                appointment.status = 'Completed'
                appointment.save()

                # Create billing record if not exists
                from .models import Billing
                existing_bill = Billing.objects.filter(appointment=appointment).first()
                if not existing_bill:
                    consultation_fee = float(doctor.consultation_fee) if doctor.consultation_fee else 500.00
                    Billing.objects.create(
                        patient=appointment.patient,
                        appointment=appointment,
                        doctor=doctor,
                        billing_type='appointment',
                        amount=consultation_fee,
                        total_amount=consultation_fee,
                        description=f"Consultation with Dr. {doctor.full_name}",
                        status='pending',
                        due_date=appointment.appointment_date
                    )

                return Response({
                    'success': True,
                    'message': 'Appointment completed successfully',
                    'appointment': {
                        'id': appointment.id,
                        'status': appointment.status
                    }
                })
            else:
                return Response({
                    'success': False,
                    'error': 'Appointment is already completed'
                }, status=400)

        except Appointment.DoesNotExist:
            return Response({'success': False, 'error': 'Appointment not found'}, status=404)
        except Exception as e:
            logger.error(f"Error completing appointment: {str(e)}")
            return Response({'success': False, 'error': str(e)}, status=500)


class RescheduleAppointmentView(APIView):
    """Reschedule appointment view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def put(self, request, appointment_id):
        """Reschedule appointment"""
        try:
            doctor = get_object_or_404(DoctorProfile, user=request.user)
            appointment = get_object_or_404(Appointment, id=appointment_id, doctor=doctor)

            new_date = request.data.get('appointment_date')
            new_time = request.data.get('appointment_time')

            if not new_date or not new_time:
                return Response({
                    'success': False,
                    'error': 'New date and time are required'
                }, status=400)

            # Check if new slot is available
            existing = Appointment.objects.filter(
                doctor=doctor,
                appointment_date=new_date,
                appointment_time=new_time,
                status__in=['Scheduled', 'Confirmed']
            ).exclude(id=appointment_id).exists()

            if existing:
                return Response({
                    'success': False,
                    'error': 'This time slot is already booked'
                }, status=400)

            # Update appointment
            appointment.appointment_date = new_date
            appointment.appointment_time = new_time
            appointment.status = 'Scheduled'
            appointment.save()

            return Response({
                'success': True,
                'message': 'Appointment rescheduled successfully',
                'appointment': {
                    'id': appointment.id,
                    'date': appointment.appointment_date,
                    'time': appointment.appointment_time,
                    'status': appointment.status
                }
            })

        except Appointment.DoesNotExist:
            return Response({'success': False, 'error': 'Appointment not found'}, status=404)
        except Exception as e:
            logger.error(f"Error rescheduling appointment: {str(e)}")
            return Response({'success': False, 'error': str(e)}, status=500)


class SendToPharmacyView(APIView):
    """Send prescription to pharmacy view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, prescription_id):
        """Send prescription to pharmacy"""
        try:
            doctor = get_object_or_404(DoctorProfile, user=request.user)
            prescription = get_object_or_404(Prescription, id=prescription_id, doctor=doctor)

            if prescription.status in ['sent_to_pharmacy', 'ready_for_pickup', 'dispensed']:
                return Response({
                    'success': False,
                    'error': f'Prescription is already {prescription.status}'
                }, status=400)

            # Update status
            prescription.status = 'sent_to_pharmacy'
            prescription.sent_to_pharmacy_at = timezone.now()
            prescription.save()

            return Response({
                'success': True,
                'message': 'Prescription sent to pharmacy successfully',
                'prescription': {
                    'id': prescription.id,
                    'status': prescription.status,
                    'sent_to_pharmacy_at': prescription.sent_to_pharmacy_at
                }
            })

        except Prescription.DoesNotExist:
            return Response({'success': False, 'error': 'Prescription not found'}, status=404)
        except Exception as e:
            logger.error(f"Error sending to pharmacy: {str(e)}")
            return Response({'success': False, 'error': str(e)}, status=500)


# In your views.py - Update SendPrescriptionToPharmacyView

# In your views.py - REPLACE the current SendPrescriptionToPharmacyView with this:

class SendPrescriptionToPharmacyView(APIView):
    """Send prescription to pharmacy - FIXED VERSION"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, prescription_id):
        try:
            user = request.user
            print(f"\n📤 SENDING PRESCRIPTION TO PHARMACY")
            print(f"User: {user.username}")
            print(f"Prescription ID: {prescription_id}")

            # Check if user is authorized (doctor or admin)
            if not (user.groups.filter(name='Doctor').exists() or user.is_staff):
                return Response({
                    'success': False,
                    'message': 'Only doctors can send prescriptions to pharmacy'
                }, status=403)

            # Get prescription with all related data
            try:
                prescription = Prescription.objects.select_related(
                    'patient', 'doctor', 'pharmacy'
                ).get(id=prescription_id)
                print(f"✅ Found prescription: {prescription.prescription_id}")
                print(f"Current status: {prescription.status}")
                print(f"Current pharmacy: {prescription.pharmacy}")
            except Prescription.DoesNotExist:
                return Response({
                    'success': False,
                    'message': 'Prescription not found'
                }, status=404)

            # Check if prescription belongs to this doctor
            if hasattr(user, 'doctor_profile') and prescription.doctor.user != user and not user.is_staff:
                return Response({
                    'success': False,
                    'message': 'You can only send your own prescriptions to pharmacy'
                }, status=403)

            # Check if already sent to pharmacy
            if prescription.status in ['sent_to_pharmacy', 'processing', 'ready_for_pickup', 'dispensed']:
                return Response({
                    'success': False,
                    'message': f'Prescription is already {prescription.status}'
                }, status=400)

            # ====== CRITICAL: Get or assign pharmacy ======
            pharmacy = prescription.pharmacy

            if not pharmacy:
                # Try to find active pharmacy
                pharmacy = Pharmacy.objects.filter(is_active=True).first()

                if not pharmacy:
                    # Create default pharmacy if none exists
                    pharmacy = Pharmacy.objects.create(
                        name="Hospital Pharmacy",
                        location="Main Building, Ground Floor",
                        phone="+91-1234567890",
                        email="pharmacy@hospital.com",
                        is_active=True
                    )
                    print(f"🏥 Created default pharmacy: {pharmacy.name}")

                prescription.pharmacy = pharmacy
                print(f"🏥 Assigned pharmacy: {pharmacy.name} (ID: {pharmacy.id})")

            # ====== CRITICAL: Update status and timestamp ======
            prescription.status = 'sent_to_pharmacy'
            prescription.sent_to_pharmacy_at = timezone.now()
            prescription.pharmacy = pharmacy

            # Save the prescription
            prescription.save()
            print(f"✅ Updated status to: {prescription.status}")
            print(f"✅ Sent timestamp: {prescription.sent_to_pharmacy_at}")

            # ====== AUTO-CREATE BILLING ======
            try:
                # Check if billing already exists
                existing_billing = Billing.objects.filter(prescription=prescription).first()

                if not existing_billing and prescription.total_amount > 0:
                    # Create billing record
                    billing = Billing.objects.create(
                        patient=prescription.patient,
                        prescription=prescription,
                        doctor=prescription.doctor,
                        billing_type='prescription',
                        amount=prescription.total_amount,
                        tax=Decimal('0.00'),
                        discount=Decimal('0.00'),
                        total_amount=prescription.total_amount,
                        status='pending',
                        description=f"Prescription #{prescription.prescription_id} - {prescription.diagnosis[:50] if prescription.diagnosis else 'Medicines'}",
                        issue_date=timezone.now().date(),
                        due_date=prescription.valid_until or (timezone.now().date() + timedelta(days=30)),
                        items=prescription.medicines if prescription.medicines else [],
                        notes=f"Prescribed by Dr. {prescription.doctor.full_name if prescription.doctor else 'Unknown'}"
                    )
                    print(f"💰 Created billing: {billing.billing_id}")

                    # Link billing to prescription
                    prescription.billing = billing
                    prescription.save(update_fields=['billing'])
                elif existing_billing:
                    print(f"💰 Billing already exists: {existing_billing.billing_id}")

            except Exception as billing_error:
                print(f"⚠️ Error creating billing: {str(billing_error)}")

            # ====== VERIFY THE UPDATE ======
            # Refresh from database to verify
            prescription.refresh_from_db()
            print(f"\n✅ VERIFICATION:")
            print(f"   Status: {prescription.status}")
            print(f"   Pharmacy: {prescription.pharmacy}")
            print(f"   Sent At: {prescription.sent_to_pharmacy_at}")

            return Response({
                'success': True,
                'message': 'Prescription sent to pharmacy successfully',
                'prescription': {
                    'id': prescription.id,
                    'prescription_id': prescription.prescription_id,
                    'status': prescription.status,
                    'pharmacy': {
                        'id': prescription.pharmacy.id,
                        'name': prescription.pharmacy.name
                    },
                    'sent_to_pharmacy_at': prescription.sent_to_pharmacy_at,
                    'patient_name': prescription.patient.full_name if prescription.patient else 'Unknown',
                    'doctor_name': prescription.doctor.full_name if prescription.doctor else 'Unknown',
                    'total_amount': float(prescription.total_amount) if prescription.total_amount else 0
                }
            })

        except Exception as e:
            print(f"❌ Error sending prescription to pharmacy: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)



class PrintPrescriptionView(APIView):
    """Print prescription view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, prescription_id):
        """Print prescription as PDF"""
        try:
            prescription = get_object_or_404(Prescription, id=prescription_id)

            # Check if user has permission
            if request.user != prescription.doctor.user and not request.user.is_staff:
                return Response({'error': 'Unauthorized'}, status=403)

            # Create simple text representation
            text = f"""
            PRESCRIPTION
            =================================
            ID: {prescription.prescription_id}
            Date: {prescription.prescribed_date}
            Valid Until: {prescription.valid_until}

            Patient: {prescription.patient.full_name}
            Doctor: Dr. {prescription.doctor.full_name}
            Specialization: {prescription.doctor.specialization}

            Diagnosis: {prescription.diagnosis}
            Instructions: {prescription.instructions}

            Medicines:
            """

            medicines_list = ensure_medicines_list(prescription.medicines)
            for i, med in enumerate(medicines_list):
                if isinstance(med, dict):
                    text += f"\n{i + 1}. {med.get('medicine_name', 'Unknown')} - {med.get('dosage', '')} ({med.get('frequency', '')})"
                else:
                    text += f"\n{i + 1}. {str(med)}"

            text += f"\n\nTotal Amount: ₹{prescription.total_amount}"
            text += f"\nStatus: {prescription.status}"
            text += f"\n================================="

            return Response({
                'success': True,
                'text': text,
                'prescription': {
                    'id': prescription.id,
                    'prescription_id': prescription.prescription_id,
                    'patient_name': prescription.patient.full_name,
                    'doctor_name': prescription.doctor.full_name,
                    'diagnosis': prescription.diagnosis,
                    'total_amount': float(prescription.total_amount)
                }
            })

        except Prescription.DoesNotExist:
            return Response({'success': False, 'error': 'Prescription not found'}, status=404)
        except Exception as e:
            logger.error(f"Error printing prescription: {str(e)}")
            return Response({'success': False, 'error': str(e)}, status=500)


# In views.py - Add this view class
class BillingPaymentStatusView(APIView):
    """Get billing payment status view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, billing_id):
        """Get payment status for a bill"""
        try:
            print(f"🔍 Getting payment status for billing: {billing_id}")

            billing = None

            # Try to find bill by UUID
            try:
                billing = Billing.objects.get(billing_id=billing_id)
                print(f"✅ Found by UUID billing_id: {billing.billing_id}")
            except Billing.DoesNotExist:
                # Try by numeric ID
                try:
                    numeric_id = int(billing_id)
                    billing = Billing.objects.get(id=numeric_id)
                    print(f"✅ Found by numeric ID: {billing.id}, UUID: {billing.billing_id}")
                except (ValueError, Billing.DoesNotExist):
                    print(f"❌ Bill not found with ID/UUID: {billing_id}")
                    return Response({
                        'success': False,
                        'error': 'Bill not found'
                    }, status=404)

            # Check if user has permission to view this bill
            patient = get_object_or_404(PatientProfile, user=request.user)
            if billing.patient != patient:
                if not (request.user.is_staff or request.user.groups.filter(name='Admin').exists()):
                    return Response({
                        'success': False,
                        'error': 'Unauthorized to view this bill'
                    }, status=403)

            return Response({
                'success': True,
                'billing_id': billing.billing_id,
                'billing_numeric_id': billing.id,
                'status': billing.status,
                'stripe_payment_status': billing.stripe_payment_status,
                'stripe_payment_intent_id': billing.stripe_payment_intent_id,
                'receipt_url': billing.stripe_receipt_url,
                'total_amount': float(billing.total_amount),
                'description': billing.description,
                'payment_method': billing.payment_method,
                'paid_date': billing.paid_date,
                'can_pay': billing.status in ['pending', 'partially_paid']
            })

        except Exception as e:
            print(f"❌ Error getting payment status: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


# Also add this view for sync bills
class SyncBillsView(APIView):
    """Sync bills view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Sync patient bills"""
        try:
            patient = get_object_or_404(PatientProfile, user=request.user)

            # This is a placeholder - implement actual sync logic
            print(f"🔍 Syncing bills for patient: {patient.full_name}")

            return Response({
                'success': True,
                'message': 'Bills synced successfully',
                'synced': True
            })
        except Exception as e:
            print(f"❌ Error syncing bills: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


# Add this view for admin bill detail
class AdminBillDetailView(APIView):
    """Admin bill detail view"""
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, bill_id):
        """Get bill details for admin"""
        try:
            billing = Billing.objects.get(id=bill_id)

            return Response({
                'success': True,
                'bill': {
                    'id': billing.id,
                    'billing_id': billing.billing_id,
                    'patient_id': billing.patient.id,
                    'patient_name': billing.patient.full_name,
                    'amount': float(billing.amount),
                    'total_amount': float(billing.total_amount),
                    'status': billing.status,
                    'payment_method': billing.payment_method,
                    'paid_date': billing.paid_date,
                    'description': billing.description,
                    'issue_date': billing.issue_date,
                    'due_date': billing.due_date,
                    'created_at': billing.created_at
                }
            })
        except Billing.DoesNotExist:
            return Response({
                'success': False,
                'error': 'Bill not found'
            }, status=404)
        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


# Add these views to your views.py
class AdminMedicinesView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        try:
            medicines = Medicine.objects.all().order_by('-created_at')

            search = request.GET.get('search', '')
            category = request.GET.get('category', 'all')
            specialization = request.GET.get('specialization', 'all')
            availability = request.GET.get('availability', 'all')

            if search:
                medicines = medicines.filter(
                    Q(name__icontains=search) |
                    Q(generic_name__icontains=search) |
                    Q(brand__icontains=search) |
                    Q(medicine_id__icontains=search)
                )

            if category != 'all':
                medicines = medicines.filter(category=category)

            if specialization != 'all':
                medicines = medicines.filter(specialization=specialization)

            if availability != 'all':
                if availability == 'available':
                    medicines = medicines.filter(is_available=True)
                elif availability == 'unavailable':
                    medicines = medicines.filter(is_available=False)
                elif availability == 'low_stock':
                    medicines = medicines.filter(quantity__lte=F('reorder_level'))

            # Pagination
            page = int(request.GET.get('page', 1))
            limit = int(request.GET.get('limit', 50))
            offset = (page - 1) * limit

            total = medicines.count()
            medicines = medicines[offset:offset + limit]

            serializer = MedicineSerializer(medicines, many=True)

            return Response({
                'success': True,
                'medicines': serializer.data,
                'total': total,
                'page': page,
                'pages': (total + limit - 1) // limit
            })
        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


class AdminCreateMedicineView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request):
        try:
            data = request.data
            print(f"📦 Creating medicine with data: {data}")  # Debug log

            # Validate required fields
            required_fields = ['name', 'category', 'quantity', 'unit_price']
            for field in required_fields:
                if field not in data or not data.get(field):
                    print(f"❌ Missing required field: {field}")  # Debug log
                    return Response({
                        'success': False,
                        'error': f'{field} is required'
                    }, status=400)

            # Validate data types
            try:
                data['quantity'] = int(data['quantity'])
                data['unit_price'] = float(data['unit_price'])

                if data['quantity'] < 0:
                    return Response({
                        'success': False,
                        'error': 'Quantity cannot be negative'
                    }, status=400)

                if data['unit_price'] <= 0:
                    return Response({
                        'success': False,
                        'error': 'Unit price must be greater than 0'
                    }, status=400)

            except (ValueError, TypeError) as e:
                return Response({
                    'success': False,
                    'error': f'Invalid number format: {str(e)}'
                }, status=400)

            # Set default values for optional fields
            if not data.get('specialization'):
                data['specialization'] = 'general'

            if not data.get('reorder_level'):
                data['reorder_level'] = 10

            if 'requires_prescription' not in data:
                data['requires_prescription'] = True

            if 'is_available' not in data:
                data['is_available'] = True

            # Handle pharmacy assignment
            if not data.get('pharmacy'):
                default_pharmacy = Pharmacy.objects.filter(is_active=True).first()
                if not default_pharmacy:
                    default_pharmacy = Pharmacy.objects.create(
                        name="Hospital Main Pharmacy",
                        location="Main Building, Ground Floor",
                        phone="+91-XXXXXXXXXX",
                        is_active=True
                    )
                data['pharmacy'] = default_pharmacy.id
                print(f"✅ Assigned default pharmacy: {default_pharmacy.id}")  # Debug log

            print(f"📦 Final data for serializer: {data}")  # Debug log

            # Create medicine
            serializer = MedicineSerializer(data=data)
            if serializer.is_valid():
                medicine = serializer.save()
                print(f"✅ Medicine created successfully: {medicine.id}")  # Debug log

                return Response({
                    'success': True,
                    'message': 'Medicine created successfully',
                    'medicine': MedicineSerializer(medicine).data
                }, status=201)
            else:
                print(f"❌ Serializer errors: {serializer.errors}")  # Debug log
                return Response({
                    'success': False,
                    'error': serializer.errors
                }, status=400)

        except Exception as e:
            print(f"❌ Exception in AdminCreateMedicineView: {str(e)}")  # Debug log
            import traceback
            traceback.print_exc()
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


class AdminUpdateMedicineView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def put(self, request, medicine_id):
        try:
            medicine = Medicine.objects.get(id=medicine_id)

            # Update medicine
            serializer = MedicineSerializer(medicine, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response({
                    'success': True,
                    'message': 'Medicine updated successfully',
                    'medicine': serializer.data
                })
            else:
                return Response({
                    'success': False,
                    'error': serializer.errors
                }, status=400)
        except Medicine.DoesNotExist:
            return Response({
                'success': False,
                'error': 'Medicine not found'
            }, status=404)
        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


class AdminDeleteMedicineView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def delete(self, request, medicine_id):
        try:
            medicine = Medicine.objects.get(id=medicine_id)
            medicine.delete()

            return Response({
                'success': True,
                'message': 'Medicine deleted successfully'
            })
        except Medicine.DoesNotExist:
            return Response({
                'success': False,
                'error': 'Medicine not found'
            }, status=404)
        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


# Add endpoints for HospitalFacility and Resource
class AdminHospitalFacilitiesView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        try:
            facilities = HospitalFacility.objects.all().order_by('name')
            serializer = HospitalFacilitySerializer(facilities, many=True)

            return Response({
                'success': True,
                'facilities': serializer.data,
                'total': facilities.count()
            })
        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


class AdminResourcesView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        try:
            resources = Resource.objects.all().order_by('name')
            serializer = ResourceSerializer(resources, many=True)

            return Response({
                'success': True,
                'data': serializer.data,  # Frontend looks for 'data' array
                'count': resources.count(),
                'total': resources.count(),
                'resources': serializer.data  # Keep both for compatibility
            })
        except Exception as e:
            print(f"❌ Error fetching resources: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)

    def post(self, request):
        """Create new resource"""
        try:
            serializer = ResourceSerializer(data=request.data)
            if serializer.is_valid():
                serializer.save()
                return Response({
                    'success': True,
                    'message': 'Resource created successfully',
                    'data': serializer.data
                }, status=201)
            else:
                return Response({
                    'success': False,
                    'errors': serializer.errors
                }, status=400)
        except Exception as e:
            print(f"❌ Error creating resource: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


class AdminResourceDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get_object(self, resource_id):
        try:
            return Resource.objects.get(id=resource_id)
        except Resource.DoesNotExist:
            return None

    def get(self, request, resource_id):
        resource = self.get_object(resource_id)
        if not resource:
            return Response({
                'success': False,
                'error': 'Resource not found'
            }, status=404)

        serializer = ResourceSerializer(resource)
        return Response({
            'success': True,
            'data': serializer.data
        })

    def put(self, request, resource_id):
        resource = self.get_object(resource_id)
        if not resource:
            return Response({
                'success': False,
                'error': 'Resource not found'
            }, status=404)

        serializer = ResourceSerializer(resource, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response({
                'success': True,
                'message': 'Resource updated successfully',
                'data': serializer.data
            })
        return Response({
            'success': False,
            'errors': serializer.errors
        }, status=400)

    def delete(self, request, resource_id):
        resource = self.get_object(resource_id)
        if not resource:
            return Response({
                'success': False,
                'error': 'Resource not found'
            }, status=404)

        resource.delete()
        return Response({
            'success': True,
            'message': 'Resource deleted successfully'
        })


class AdminStatsView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        try:
            # Medicine stats
            total_medicines = Medicine.objects.count()
            available_medicines = Medicine.objects.filter(is_available=True).count()
            low_stock_medicines = Medicine.objects.filter(quantity__lte=F('reorder_level')).count()

            # Facility stats
            total_facilities = HospitalFacility.objects.count()
            available_facilities = HospitalFacility.objects.filter(status='available').count()

            # Resource stats
            total_resources = Resource.objects.count()
            available_resources = Resource.objects.filter(status='available').count()

            return Response({
                'success': True,
                'stats': {
                    'medicines': {
                        'total': total_medicines,
                        'available': available_medicines,
                        'low_stock': low_stock_medicines
                    },
                    'facilities': {
                        'total': total_facilities,
                        'available': available_facilities
                    },
                    'resources': {
                        'total': total_resources,
                        'available': available_resources
                    }
                }
            })
        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


# In views.py - Replace the existing PrescriptionUpdateAPIView

class PrescriptionUpdateAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def put(self, request, pk):
        try:
            print(f"\n=== PRESCRIPTION UPDATE REQUEST ===")
            print(f"User: {request.user.username}")
            print(f"Prescription ID: {pk}")
            print(f"Request data: {request.data}")

            # Get the prescription
            prescription = Prescription.objects.get(id=pk)
            print(f"Found prescription: {prescription.prescription_id}")

            # Check if user is authorized
            is_admin = request.user.is_superuser or request.user.groups.filter(name='Admin').exists()
            is_doctor = request.user.groups.filter(name='Doctor').exists() or hasattr(request.user, 'doctor_profile')

            print(f"User is admin: {is_admin}")
            print(f"User is doctor: {is_doctor}")

            if not (is_admin or (is_doctor and prescription.doctor.user == request.user)):
                return Response(
                    {"error": "You are not authorized to update this prescription"},
                    status=status.HTTP_403_FORBIDDEN
                )

            # Validate data
            if 'medicines' in request.data:
                medicines_data = request.data['medicines']
                if not isinstance(medicines_data, list):
                    return Response(
                        {"error": "Medicines must be a list"},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Validate each medicine
                validated_medicines = []
                total_amount = 0.0
                total_quantity = 0

                for i, medicine in enumerate(medicines_data):
                    if not isinstance(medicine, dict):
                        return Response(
                            {"error": f"Medicine at index {i} must be a dictionary"},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    # Check required fields
                    if 'medicine_id' not in medicine and 'medicine_name' not in medicine:
                        return Response(
                            {"error": f"Medicine at index {i} must have medicine_id or medicine_name"},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    # Get medicine name
                    medicine_name = medicine.get('medicine_name')
                    if not medicine_name and 'medicine_id' in medicine:
                        try:
                            med_obj = Medicine.objects.get(id=medicine['medicine_id'])
                            medicine_name = med_obj.name
                        except Medicine.DoesNotExist:
                            medicine_name = f"Medicine {i + 1}"

                    # Calculate total price
                    quantity = int(medicine.get('quantity', 1))
                    unit_price = float(medicine.get('unit_price', 0))
                    total_price = quantity * unit_price

                    medicine_data = {
                        'medicine_name': medicine_name,
                        'quantity': quantity,
                        'unit_price': unit_price,
                        'total_price': total_price,
                        'dosage': medicine.get('dosage', '1 tablet'),
                        'frequency': medicine.get('frequency', 'twice_daily'),
                        'duration': int(medicine.get('duration', 7)),
                        'duration_unit': medicine.get('duration_unit', 'days'),
                        'route': medicine.get('route', 'oral'),
                        'timing': medicine.get('timing', 'after_meals'),
                        'take_with_food': medicine.get('take_with_food', 'after_meal'),
                        'special_instructions': medicine.get('special_instructions', ''),
                        'medicine_type': medicine.get('medicine_type', 'tablet')
                    }

                    validated_medicines.append(medicine_data)
                    total_amount += total_price
                    total_quantity += quantity

                # Update prescription with validated medicines
                prescription.medicines = validated_medicines
                prescription.total_amount = total_amount
                prescription.total_quantity = total_quantity
                prescription.total_medicines = len(validated_medicines)

            # Update other fields
            if 'diagnosis' in request.data:
                prescription.diagnosis = request.data['diagnosis']
            if 'instructions' in request.data:
                prescription.instructions = request.data['instructions']
            if 'notes' in request.data:
                prescription.notes = request.data['notes']
            if 'status' in request.data:
                prescription.status = request.data['status']
            if 'valid_until' in request.data:
                prescription.valid_until = request.data['valid_until']
            if 'next_followup' in request.data:
                prescription.next_followup = request.data['next_followup']

            # Handle send to pharmacy
            if request.data.get('send_to_pharmacy'):
                prescription.status = 'sent_to_pharmacy'
                prescription.sent_to_pharmacy_at = timezone.now()

            prescription.updated_at = timezone.now()
            prescription.save()

            print(f"✅ Prescription updated successfully!")
            print(f"New status: {prescription.status}")
            print(f"Total amount: {prescription.total_amount}")

            # Return updated prescription
            serializer = PrescriptionSerializer(prescription)

            return Response({
                "success": True,
                "message": "Prescription updated successfully",
                "prescription": serializer.data
            }, status=status.HTTP_200_OK)

        except Prescription.DoesNotExist:
            return Response(
                {"error": "Prescription not found"},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            print(f"❌ Error updating prescription: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response(
                {"error": f"An error occurred: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class DoctorUpdatePrescriptionView(APIView):
    """Prescription update for doctors with automatic bill update"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def put(self, request, prescription_id):
        try:
            print(f"\n=== DOCTOR PRESCRIPTION UPDATE ===")
            print(f"Doctor: {request.user.username}")
            print(f"Prescription ID: {prescription_id}")
            print(f"Request data: {request.data}")

            # Get prescription
            prescription = Prescription.objects.get(id=prescription_id)

            # Verify doctor owns this prescription
            try:
                doctor = DoctorProfile.objects.get(user=request.user)
            except DoctorProfile.DoesNotExist:
                return Response({
                    'success': False,
                    'error': 'Only doctors can update prescriptions'
                }, status=403)

            if prescription.doctor != doctor:
                return Response({
                    'success': False,
                    'error': 'You can only update your own prescriptions'
                }, status=403)

            # Store old values for comparison
            old_total_amount = float(prescription.total_amount)
            old_medicines = prescription.medicines.copy() if prescription.medicines else []
            medicines_changed = False

            # Simple update - only allow updating specific fields
            allowed_fields = ['diagnosis', 'instructions', 'notes', 'medicines',
                              'valid_until', 'next_followup', 'status']

            # Handle medicines update first (as it affects totals)
            if 'medicines' in request.data:
                medicines_data = request.data['medicines']
                medicines_changed = True

                if isinstance(medicines_data, list):
                    # Recalculate totals
                    total_amount = 0
                    total_quantity = 0

                    print(f"Processing {len(medicines_data)} medicines")

                    for medicine in medicines_data:
                        quantity = int(medicine.get('quantity', 1))
                        unit_price = float(medicine.get('unit_price', 0))
                        total_price = quantity * unit_price

                        # Add calculated fields
                        medicine['total_price'] = total_price
                        medicine['quantity'] = quantity
                        medicine['unit_price'] = unit_price

                        total_amount += total_price
                        total_quantity += quantity

                        print(f"  Medicine: {medicine.get('name')}, "
                              f"Qty: {quantity}, Price: {unit_price}, "
                              f"Total: {total_price}")

                    prescription.medicines = medicines_data
                    prescription.total_amount = total_amount
                    prescription.total_quantity = total_quantity
                    prescription.total_medicines = len(medicines_data)

                    print(f"New total amount: {total_amount} (was: {old_total_amount})")

            # Update other fields
            if 'diagnosis' in request.data:
                prescription.diagnosis = request.data['diagnosis']
            if 'instructions' in request.data:
                prescription.instructions = request.data['instructions']
            if 'notes' in request.data:
                prescription.notes = request.data['notes']
            if 'status' in request.data:
                prescription.status = request.data['status']
            if 'valid_until' in request.data:
                prescription.valid_until = request.data['valid_until']
            if 'next_followup' in request.data:
                prescription.next_followup = request.data['next_followup']

            prescription.updated_at = timezone.now()

            # Save the prescription (this triggers the post_save signal)
            prescription.save()

            print(f"✅ Prescription saved successfully")
            print(f"New medicine count: {prescription.total_medicines}")
            print(f"New total amount: {prescription.total_amount}")

            # Get or create the associated billing
            bill_updated = False
            bill_details = None

            try:
                # Check if prescription has a billing
                from core.models import Billing

                # Method 1: Try to get existing bill
                bill = Billing.objects.filter(
                    prescription=prescription,
                    billing_type='prescription'
                ).first()

                if bill:
                    print(f"Found existing bill: {bill.billing_id}")

                    # Update the existing bill if medicines or amount changed
                    if medicines_changed or abs(float(bill.total_amount) - float(prescription.total_amount)) > 0.01:
                        bill.amount = prescription.total_amount
                        bill.total_amount = prescription.total_amount
                        bill.items = prescription.get_billing_items()

                        # Update description
                        diag_text = prescription.diagnosis[:50] if prescription.diagnosis else 'Medicines'
                        bill.description = f"Prescription #{prescription.prescription_id} - {diag_text}"

                        bill.updated_at = timezone.now()
                        bill.save()

                        bill_updated = True
                        bill_details = {
                            'billing_id': bill.billing_id,
                            'amount': float(bill.total_amount),
                            'status': bill.status
                        }

                        print(f"✅ Bill updated: {bill.billing_id}")
                    else:
                        print(f"ℹ️  No bill update needed")
                else:
                    print(f"ℹ️  No existing bill found for prescription")

                    # Check if we should create a bill
                    if prescription.total_amount > 0:
                        # Try to trigger bill creation via signal
                        from core.signals import handle_prescription_billing
                        handle_prescription_billing(
                            sender=Prescription,
                            instance=prescription,
                            created=False
                        )

                        # Check if bill was created
                        bill = Billing.objects.filter(
                            prescription=prescription,
                            billing_type='prescription'
                        ).first()

                        if bill:
                            bill_updated = True
                            bill_details = {
                                'billing_id': bill.billing_id,
                                'amount': float(bill.total_amount),
                                'status': bill.status
                            }
                            print(f"✅ New bill created: {bill.billing_id}")

            except Exception as bill_error:
                print(f"⚠️  Error updating bill: {bill_error}")
                # Don't fail the prescription update if bill update fails

            # Prepare response
            response_data = {
                'success': True,
                'message': 'Prescription updated successfully',
                'prescription': {
                    'id': prescription.id,
                    'prescription_id': prescription.prescription_id,
                    'status': prescription.status,
                    'diagnosis': prescription.diagnosis,
                    'total_amount': float(prescription.total_amount),
                    'total_medicines': prescription.total_medicines
                }
            }

            if bill_updated and bill_details:
                response_data['bill_updated'] = True
                response_data['bill'] = bill_details
                response_data['message'] = 'Prescription and bill updated successfully'
            elif bill_updated:
                response_data['bill_updated'] = True
                response_data['message'] = 'Prescription and bill updated successfully'
            else:
                response_data['bill_updated'] = False

            print(f"✅ Update complete")
            return Response(response_data)

        except Prescription.DoesNotExist:
            print(f"❌ Prescription {prescription_id} not found")
            return Response({
                'success': False,
                'error': 'Prescription not found'
            }, status=404)
        except Exception as e:
            print(f"❌ Error updating prescription: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)



# Add this function in views.py after admin_dashboard_stats function:
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_dashboard_recent_activity(request):
    """Admin dashboard recent activity"""
    if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
        return Response({'error': 'Unauthorized'}, status=403)

    today = date.today()
    week_ago = today - timedelta(days=7)

    # Recent users
    recent_users = User.objects.filter(date_joined__gte=week_ago).order_by('-date_joined')[:10]

    # Recent appointments
    recent_appointments = Appointment.objects.filter(
        appointment_date__gte=week_ago
    ).select_related('patient', 'doctor').order_by('-appointment_date')[:10]

    # Recent bills
    recent_bills = Billing.objects.filter(created_at__gte=week_ago).order_by('-created_at')[:10]

    # Recent prescriptions
    recent_prescriptions = Prescription.objects.filter(
        prescribed_date__gte=week_ago
    ).select_related('patient', 'doctor').order_by('-prescribed_date')[:10]

    return Response({
        'recent_users': UserSerializer(recent_users, many=True).data,
        'recent_appointments': AppointmentSerializer(recent_appointments, many=True).data,
        'recent_bills': BillingSerializer(recent_bills, many=True).data,
        'recent_prescriptions': PrescriptionSerializer(recent_prescriptions, many=True).data,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def force_sync_patient_bills(request):
    """Force sync all missing bills for the current patient"""
    try:
        patient = get_object_or_404(PatientProfile, user=request.user)

        # Use the check_and_create_missing_bills method
        view = PatientBillsView()
        view.check_and_create_missing_bills(patient)

        # Get updated bills count
        bills_count = Billing.objects.filter(patient=patient).count()

        return Response({
            'success': True,
            'message': f'Bills synchronized successfully. Total bills: {bills_count}',
            'total_bills': bills_count
        })

    except Exception as e:
        print(f"❌ Error syncing bills: {str(e)}")
        return Response({
            'success': False,
            'error': str(e)
        }, status=500)


# In views.py - Add this function

def create_missing_bills_for_patient(patient):
    """Create missing appointment and prescription bills for a patient"""
    created_count = 0

    # ============ CREATE MISSING APPOINTMENT BILLS ============
    appointments_without_bills = Appointment.objects.filter(
        patient=patient,
        status__in=['Scheduled', 'Confirmed', 'Completed']
    ).exclude(
        id__in=Billing.objects.filter(
            patient=patient,
            appointment__isnull=False
        ).values('appointment_id')
    )

    for appointment in appointments_without_bills:
        if appointment.doctor:
            try:
                consultation_fee = float(
                    appointment.doctor.consultation_fee) if appointment.doctor.consultation_fee else 500.00

                Billing.objects.create(
                    patient=appointment.patient,
                    appointment=appointment,
                    doctor=appointment.doctor,
                    billing_type='appointment',
                    amount=consultation_fee,
                    tax=0.00,
                    discount=0.00,
                    total_amount=consultation_fee,
                    description=f"Consultation with Dr. {appointment.doctor.full_name} - {appointment.reason}",
                    status='pending',
                    issue_date=appointment.appointment_date,
                    due_date=appointment.appointment_date + timedelta(days=30),
                    items=[{
                        'name': f'Consultation with Dr. {appointment.doctor.full_name}',
                        'description': f'{appointment.doctor.specialization} Consultation',
                        'quantity': 1,
                        'unit_price': consultation_fee,
                        'total': consultation_fee,
                        'type': 'consultation'
                    }],
                    notes=f'Appointment on {appointment.appointment_date} at {appointment.appointment_time}. Reason: {appointment.reason}'
                )
                created_count += 1
                print(f"✅ Created appointment bill for appointment {appointment.id}")
            except Exception as e:
                print(f"❌ Error creating appointment bill: {e}")

    # ============ CREATE MISSING PRESCRIPTION BILLS ============
    prescriptions_without_bills = Prescription.objects.filter(
        patient=patient,
        total_amount__gt=0
    ).exclude(
        id__in=Billing.objects.filter(
            patient=patient,
            prescription__isnull=False
        ).values('prescription_id')
    )

    for prescription in prescriptions_without_bills:
        try:
            medicines_list = ensure_medicines_list(prescription.medicines)

            billing_items = []
            for med in medicines_list:
                if isinstance(med, dict):
                    billing_items.append({
                        'name': med.get('medicine_name', 'Unknown Medicine'),
                        'description': med.get('generic_name', ''),
                        'quantity': med.get('quantity', 1),
                        'unit_price': float(med.get('unit_price', 0)),
                        'total': float(med.get('total_price', 0)),
                        'type': 'medicine'
                    })

            total_amount = prescription.total_amount
            if not total_amount or total_amount == 0:
                # Calculate total from medicines
                total_amount = sum([item['total'] for item in billing_items if 'total' in item])

            billing = Billing.objects.create(
                patient=prescription.patient,
                prescription=prescription,
                doctor=prescription.doctor,
                billing_type='prescription',
                amount=total_amount,
                tax=0.00,
                discount=0.00,
                total_amount=total_amount,
                description=f"Prescription #{prescription.prescription_id} - {prescription.diagnosis[:50] if prescription.diagnosis else 'Medicines'}",
                status='pending',
                issue_date=prescription.prescribed_date or timezone.now().date(),
                due_date=prescription.valid_until or (timezone.now().date() + timedelta(days=30)),
                items=billing_items,
                notes=f'Prescribed by Dr. {prescription.doctor.full_name if prescription.doctor else "Unknown"} on {prescription.prescribed_date}'
            )

            # Link the billing to prescription
            prescription.billing = billing
            prescription.save(update_fields=['billing'])

            created_count += 1
            print(f"✅ Created prescription bill for prescription {prescription.prescription_id}")
        except Exception as e:
            print(f"❌ Error creating prescription bill: {e}")

    return created_count


# Add this to views.py

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_missing_bills_for_all(request):
    """Admin endpoint to create missing bills for all patients"""
    try:
        if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
            return Response({'error': 'Unauthorized'}, status=403)

        patients = PatientProfile.objects.all()
        total_created = 0

        for patient in patients:
            created_count = create_missing_bills_for_patient(patient)
            total_created += created_count

        return Response({
            'success': True,
            'message': f'Created {total_created} missing bills for {patients.count()} patients',
            'total_patients': patients.count(),
            'total_bills_created': total_created
        }, status=200)

    except Exception as e:
        print(f"❌ Error creating missing bills: {str(e)}")
        return Response({
            'success': False,
            'error': str(e)
        }, status=500)


# In views.py - Add these views:

class AdminUserDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, pk):
        try:
            user = User.objects.get(id=pk)
            serializer = UserSerializer(user)
            return Response(serializer.data)
        except User.DoesNotExist:
            return Response({'error': 'User not found'}, status=404)

    def put(self, request, pk):
        try:
            user = User.objects.get(id=pk)
            serializer = UserSerializer(user, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=400)
        except User.DoesNotExist:
            return Response({'error': 'User not found'}, status=404)

    def delete(self, request, pk):
        try:
            user = User.objects.get(id=pk)
            user.delete()
            return Response({'success': True, 'message': 'User deleted'})
        except User.DoesNotExist:
            return Response({'error': 'User not found'}, status=404)


class AdminDoctorDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, pk):
        try:
            doctor = DoctorProfile.objects.get(id=pk)
            serializer = DoctorProfileSerializer(doctor)
            return Response(serializer.data)
        except DoctorProfile.DoesNotExist:
            return Response({'error': 'Doctor not found'}, status=404)

    def put(self, request, pk):
        try:
            doctor = DoctorProfile.objects.get(id=pk)
            serializer = DoctorProfileSerializer(doctor, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=400)
        except DoctorProfile.DoesNotExist:
            return Response({'error': 'Doctor not found'}, status=404)

    def delete(self, request, pk):
        try:
            doctor = DoctorProfile.objects.get(id=pk)
            doctor.delete()
            return Response({'success': True, 'message': 'Doctor deleted'})
        except DoctorProfile.DoesNotExist:
            return Response({'error': 'Doctor not found'}, status=404)


class AdminPatientDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, pk):
        try:
            patient = PatientProfile.objects.get(id=pk)
            serializer = PatientProfileSerializer(patient)
            return Response(serializer.data)
        except PatientProfile.DoesNotExist:
            return Response({'error': 'Patient not found'}, status=404)

    def put(self, request, pk):
        try:
            patient = PatientProfile.objects.get(id=pk)
            serializer = PatientProfileSerializer(patient, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=400)
        except PatientProfile.DoesNotExist:
            return Response({'error': 'Patient not found'}, status=404)

    def delete(self, request, pk):
        try:
            patient = PatientProfile.objects.get(id=pk)
            patient.delete()
            return Response({'success': True, 'message': 'Patient deleted'})
        except PatientProfile.DoesNotExist:
            return Response({'error': 'Patient not found'}, status=404)


class AdminAppointmentDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, pk):
        try:
            appointment = Appointment.objects.get(id=pk)
            serializer = AppointmentSerializer(appointment)
            return Response(serializer.data)
        except Appointment.DoesNotExist:
            return Response({'error': 'Appointment not found'}, status=404)

    def put(self, request, pk):
        try:
            appointment = Appointment.objects.get(id=pk)
            serializer = AppointmentSerializer(appointment, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=400)
        except Appointment.DoesNotExist:
            return Response({'error': 'Appointment not found'}, status=404)

    def delete(self, request, pk):
        try:
            appointment = Appointment.objects.get(id=pk)
            appointment.delete()
            return Response({'success': True, 'message': 'Appointment deleted'})
        except Appointment.DoesNotExist:
            return Response({'error': 'Appointment not found'}, status=404)


class AdminPrescriptionDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, pk):
        try:
            prescription = Prescription.objects.get(id=pk)
            serializer = PrescriptionSerializer(prescription)
            return Response(serializer.data)
        except Prescription.DoesNotExist:
            return Response({'error': 'Prescription not found'}, status=404)

    def put(self, request, pk):
        try:
            prescription = Prescription.objects.get(id=pk)
            serializer = PrescriptionSerializer(prescription, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=400)
        except Prescription.DoesNotExist:
            return Response({'error': 'Prescription not found'}, status=404)

    def delete(self, request, pk):
        try:
            prescription = Prescription.objects.get(id=pk)
            prescription.delete()
            return Response({'success': True, 'message': 'Prescription deleted'})
        except Prescription.DoesNotExist:
            return Response({'error': 'Prescription not found'}, status=404)


class AdminCreateUserView(APIView):
    """Admin create user view - COMPLETE VERSION WITH ALL FIELDS"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        """Create user with ALL profile details"""
        try:
            # Check if user is admin
            if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
                return Response({'error': 'Unauthorized'}, status=403)

            data = request.data
            user_type = data.get('user_type', 'patient')

            print(f"Creating user with type: {user_type}")

            # Validate required fields
            required_fields = ['username', 'password']
            for field in required_fields:
                if not data.get(field):
                    return Response({
                        'success': False,
                        'error': f'{field} is required'
                    }, status=400)

            # Check if user exists
            if User.objects.filter(username=data['username']).exists():
                return Response({
                    'success': False,
                    'error': 'Username already exists'
                }, status=400)

            # Start transaction to ensure all-or-nothing
            with transaction.atomic():
                # Create user
                user = User.objects.create_user(
                    username=data['username'],
                    email=data.get('email', ''),
                    password=data['password'],
                    first_name=data.get('first_name', ''),
                    last_name=data.get('last_name', ''),
                    is_active=data.get('is_active', True),
                    is_staff=data.get('is_staff', False),
                    is_superuser=data.get('is_superuser', False)
                )

                # Assign to appropriate group
                group_name_map = {
                    'admin': 'Admin',
                    'doctor': 'Doctor',
                    'pharmacist': 'Pharmacist',
                    'staff': 'Staff',
                    'patient': 'Patient'
                }

                group_name = group_name_map.get(user_type, 'Patient')
                group, created = Group.objects.get_or_create(name=group_name)
                user.groups.add(group)

                # Set admin/staff permissions
                if user_type == 'admin':
                    user.is_staff = True
                    user.is_superuser = True
                    user.save()
                elif user_type in ['staff', 'pharmacist']:
                    user.is_staff = True
                    user.save()

                # Create specific profiles
                if user_type == 'patient':
                    self.create_patient_profile(user, data)

                elif user_type == 'doctor':
                    self.create_doctor_profile(user, data)

                elif user_type == 'pharmacist':
                    self.create_pharmacist_profile(user, data)

                elif user_type == 'staff':
                    self.create_staff_profile(user, data)

            return Response({
                'success': True,
                'message': f'User created successfully as {user_type}',
                'user_id': user.id,
                'username': user.username,
                'user_type': user_type,
                'full_name': user.get_full_name()
            }, status=201)

        except Exception as e:
            print(f"❌ Error creating user: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response({
                'success': False,
                'error': str(e)
            }, status=400)

    def create_patient_profile(self, user, data):
        """Create patient profile with ALL fields"""
        # Get full_name from data or use user's name
        full_name = data.get('full_name', '')
        if not full_name:
            full_name = f"{data.get('first_name', '')} {data.get('last_name', '')}".strip() or user.username

        patient_data = {
            'user': user,
            'full_name': full_name,
            'date_of_birth': data.get('date_of_birth'),
            'gender': data.get('gender', 'Other'),
            'blood_group': data.get('blood_group'),
            'height': data.get('height'),
            'weight': data.get('weight'),
            'contact_number': data.get('contact_number', ''),
            'emergency_contact_name': data.get('emergency_contact_name', ''),
            'emergency_contact': data.get('emergency_contact', ''),
            'address': data.get('address', ''),
            'allergies': data.get('allergies', ''),
            'chronic_conditions': data.get('chronic_conditions', ''),
            'insurance_provider': data.get('insurance_provider', ''),
            'insurance_policy_number': data.get('insurance_policy_number', ''),
        }

        # Clean empty strings to None
        for key in ['blood_group', 'height', 'weight', 'contact_number',
                    'emergency_contact_name', 'emergency_contact', 'address',
                    'insurance_provider', 'insurance_policy_number']:
            if patient_data[key] == '':
                patient_data[key] = None

        patient = PatientProfile.objects.create(**patient_data)
        print(f"✅ Created patient profile: {patient.id}, Full Name: {patient.full_name}")
        return patient

    def create_doctor_profile(self, user, data):
        """Create doctor profile with ALL fields"""
        # Get department if specified
        department_id = data.get('department_id')
        department = None
        if department_id:
            try:
                department = Department.objects.get(id=department_id)
            except Department.DoesNotExist:
                print(f"⚠️ Department with ID {department_id} not found")

        # Generate license number if not provided
        license_number = data.get('license_number', '')
        if not license_number:
            license_number = f"DR-{uuid.uuid4().hex[:8].upper()}"

        doctor_data = {
            'user': user,
            'specialization': data.get('specialization', 'General Practitioner'),
            'qualification': data.get('qualification', 'MBBS'),
            'years_of_experience': data.get('years_of_experience', 0),
            'consultation_fee': float(data.get('consultation_fee', 500.00)),
            'license_number': license_number,
            'hospital': data.get('hospital', ''),
            'phone': data.get('phone', ''),
            'address': data.get('address', ''),
            'bio': data.get('bio', ''),
            'rating': float(data.get('rating', 0.0)),
            'is_available': data.get('is_available', True),
            'department': department,
            'working_days': data.get('working_days', 'Monday-Friday'),
            'working_hours': data.get('working_hours', '9:00 AM - 5:00 PM'),
        }

        # Clean empty strings
        for key in ['hospital', 'phone', 'address', 'bio', 'working_days', 'working_hours']:
            if doctor_data[key] == '':
                doctor_data[key] = None

        doctor = DoctorProfile.objects.create(**doctor_data)
        print(
            f"✅ Created doctor profile: {doctor.id}, License: {doctor.license_number}, Specialization: {doctor.specialization}")
        return doctor

    def create_pharmacist_profile(self, user, data):
        """Create pharmacist profile with ALL fields"""
        # Get pharmacy
        pharmacy_id = data.get('pharmacy_id')
        pharmacy = None

        if pharmacy_id:
            try:
                pharmacy = Pharmacy.objects.get(id=pharmacy_id)
            except Pharmacy.DoesNotExist:
                print(f"⚠️ Pharmacy with ID {pharmacy_id} not found")

        # Create default pharmacy if none provided
        if not pharmacy:
            pharmacy = Pharmacy.objects.filter(is_active=True).first()
            if not pharmacy:
                pharmacy = Pharmacy.objects.create(
                    name="Hospital Pharmacy",
                    location="Main Building, Ground Floor",
                    phone="+91-XXXXXXXXXX",
                    email="pharmacy@hospital.com",
                    is_active=True
                )

        # Get full_name
        full_name = data.get('full_name', '')
        if not full_name:
            full_name = f"{data.get('first_name', '')} {data.get('last_name', '')}".strip() or user.username

        # Generate license number if not provided
        license_number = data.get('license_number', '')
        if not license_number:
            license_number = f"PHARM-{uuid.uuid4().hex[:8].upper()}"

        pharmacist_data = {
            'user': user,
            'full_name': full_name,
            'license_number': license_number,
            'pharmacy': pharmacy,
            'experience': data.get('experience', 0),
            'specialization': data.get('specialization', 'General Pharmacy'),
            'is_available': data.get('is_available', True),
            'contact_number': data.get('contact_number', ''),
        }

        # Clean empty strings
        for key in ['specialization', 'contact_number']:
            if pharmacist_data[key] == '':
                pharmacist_data[key] = None

        pharmacist = PharmacistProfile.objects.create(**pharmacist_data)
        print(f"✅ Created pharmacist profile: {pharmacist.id}, License: {pharmacist.license_number}")
        return pharmacist

    def create_staff_profile(self, user, data):
        """Create staff profile with ALL fields"""
        # Get department if specified
        department_id = data.get('department_id')
        department = None
        if department_id:
            try:
                department = Department.objects.get(id=department_id)
            except Department.DoesNotExist:
                print(f"⚠️ Department with ID {department_id} not found")

        # Generate staff_id
        staff_id = data.get('staff_id', '')
        if not staff_id:
            staff_id = f"STAFF-{uuid.uuid4().hex[:8].upper()}"

        staff_data = {
            'user': user,
            'staff_id': staff_id,
            'staff_type': data.get('staff_type', 'other'),
            'department': department,
            'qualification': data.get('qualification', ''),
            'experience': data.get('experience', 0),
            'date_of_joining': data.get('date_of_joining', date.today()),
            'shift_timing': data.get('shift_timing', ''),
            'emergency_contact': data.get('emergency_contact', ''),
            'address': data.get('address', ''),
            'is_active': data.get('is_active', True),
        }

        # Clean empty strings
        for key in ['qualification', 'shift_timing', 'emergency_contact', 'address']:
            if staff_data[key] == '':
                staff_data[key] = None

        staff = Staff.objects.create(**staff_data)
        print(f"✅ Created staff profile: {staff.id}, Staff ID: {staff.staff_id}, Type: {staff.staff_type}")
        return staff


class PharmacyListView(APIView):
    """Get all pharmacies"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get all pharmacies"""
        pharmacies = Pharmacy.objects.filter(is_active=True)
        data = []
        for pharmacy in pharmacies:
            data.append({
                'id': pharmacy.id,
                'name': pharmacy.name,
                'location': pharmacy.location,
                'phone': pharmacy.phone,
                'in_charge': pharmacy.in_charge,
                'opening_hours': pharmacy.opening_hours,
                'contact_person': pharmacy.contact_person,
                'contact_number': pharmacy.contact_number
            })
        return Response({'pharmacies': data})


# In views.py, update the AdminPharmaciesView class:

class AdminPharmaciesView(APIView):
    """Admin pharmacies view"""
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        """Get all pharmacies"""
        if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
            return Response({'error': 'Unauthorized'}, status=403)

        try:
            pharmacies = Pharmacy.objects.all().order_by('name')

            # Use serializer
            serializer = PharmacySerializer(pharmacies, many=True)

            # Debug logging
            print(f"🔍 Found {len(serializer.data)} pharmacies")

            # Ensure the response structure is correct
            response_data = {
                'success': True,
                'count': len(serializer.data),
                'pharmacies': serializer.data
            }

            print(f"🔍 Response data: {response_data}")

            return Response(response_data)

        except Exception as e:
            print(f"❌ Error fetching pharmacies: {str(e)}")
            import traceback
            traceback.print_exc()

            return Response({
                'success': False,
                'error': str(e),
                'count': 0,
                'pharmacies': []
            }, status=500)

    def post(self, request):
        """Create a new pharmacy"""
        if not (request.user.is_superuser or request.user.groups.filter(name='Admin').exists()):
            return Response({'error': 'Unauthorized'}, status=403)

        try:
            serializer = PharmacySerializer(data=request.data)
            if serializer.is_valid():
                serializer.save()
                return Response({
                    'success': True,
                    'message': 'Pharmacy created successfully',
                    'pharmacy': serializer.data
                }, status=201)
            else:
                return Response({
                    'success': False,
                    'errors': serializer.errors
                }, status=400)
        except Exception as e:
            print(f"❌ Error creating pharmacy: {str(e)}")
            import traceback
            traceback.print_exc()
            return Response({
                'success': False,
                'error': str(e)
            }, status=500)


# In views.py add this endpoint
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def update_prescription_bill(request, prescription_id):
    """
    Manually update bill for a prescription
    """
    try:
        prescription = Prescription.objects.get(id=prescription_id)

        # Check permission
        if not (request.user.is_staff or
                (hasattr(request.user, 'doctor_profile') and
                 prescription.doctor.user == request.user)):
            return Response(
                {'error': 'You do not have permission to update this bill'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Update the billing
        success = prescription.update_billing()

        if success:
            # Get updated bill
            bill = prescription.billing
            return Response({
                'success': True,
                'message': 'Bill updated successfully',
                'bill': {
                    'id': bill.id,
                    'billing_id': bill.billing_id,
                    'amount': bill.total_amount,
                    'status': bill.status,
                    'items': bill.items,
                    'updated_at': bill.updated_at
                },
                'prescription': {
                    'id': prescription.id,
                    'prescription_id': prescription.prescription_id,
                    'total_amount': prescription.total_amount,
                    'total_medicines': prescription.total_medicines
                }
            })
        else:
            return Response(
                {'error': 'Failed to update bill'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    except Prescription.DoesNotExist:
        return Response(
            {'error': 'Prescription not found'},
            status=status.HTTP_404_NOT_FOUND
        )
    except Exception as e:
        return Response(
            {'error': str(e)},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )


# In your Django views.py
@api_view(['GET'])
@permission_classes([IsAuthenticated, IsPharmacist])
def pharmacist_dashboard_stats(request):
    """
    Get dashboard statistics for pharmacist
    """
    try:
        pharmacist = request.user.pharmacist_profile

        # Get prescriptions for this pharmacy
        prescriptions = Prescription.objects.filter(
            pharmacy=pharmacist.pharmacy,
            status__in=['sent_to_pharmacy', 'processing', 'ready_for_pickup', 'dispensed']
        )

        # Get today's date
        today = timezone.now().date()

        # Calculate statistics
        total_prescriptions = prescriptions.count()
        pending_prescriptions = prescriptions.filter(
            status__in=['sent_to_pharmacy', 'processing']
        ).count()
        ready_prescriptions = prescriptions.filter(
            status='ready_for_pickup'
        ).count()

        # Get medicines for this pharmacy
        medicines = Medicine.objects.filter(pharmacy=pharmacist.pharmacy)
        low_stock_medicines = medicines.filter(
            quantity__lte=F('reorder_level')
        ).count()

        # Today's dispensed prescriptions
        today_dispensed = prescriptions.filter(
            status='dispensed',
            updated_at__date=today
        ).count()

        # Today's revenue
        today_revenue = prescriptions.filter(
            status='dispensed',
            updated_at__date=today
        ).aggregate(
            total=Sum('total_amount')
        )['total'] or 0

        stats = {
            'total_prescriptions': total_prescriptions,
            'pending_prescriptions': pending_prescriptions,
            'ready_prescriptions': ready_prescriptions,
            'low_stock_medicines': low_stock_medicines,
            'today_dispensed': today_dispensed,
            'today_revenue': float(today_revenue),
        }

        return Response({
            'success': True,
            'stats': stats,
            'message': 'Dashboard statistics retrieved successfully'
        })

    except PharmacistProfile.DoesNotExist:
        return Response({
            'success': False,
            'error': 'Pharmacist profile not found'
        }, status=404)
    except Exception as e:
        return Response({
            'success': False,
            'error': str(e)
        }, status=500)

# In your backend API views, add or update:
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_all_hospital_facilities(request):
    """Get all hospital facilities (admin only)"""
    if not request.user.is_staff:
        return Response({"error": "Unauthorized"}, status=status.HTTP_403_FORBIDDEN)

    facilities = HospitalFacility.objects.all()
    serializer = HospitalFacilitySerializer(facilities, many=True)
    return Response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsAdminUser])
def create_hospital_facility(request):
    """Create a new hospital facility (admin only)"""
    print("\n" + "=" * 60)
    print("CREATE HOSPITAL FACILITY VIEW")
    print("=" * 60)
    print(f"User: {request.user.username}")
    print(f"Is Admin: {request.user.is_staff}")
    print(f"Request data: {request.data}")
    print(f"Data type: {type(request.data)}")

    # Log all data fields
    for key, value in request.data.items():
        print(f"  {key}: {value} (type: {type(value).__name__})")

    serializer = HospitalFacilitySerializer(data=request.data)

    if serializer.is_valid():
        print("✅ Serializer is VALID")
        facility = serializer.save()
        print(f"✅ Facility created with ID: {facility.id}")
        return Response(serializer.data, status=status.HTTP_201_CREATED)
    else:
        print("❌ Serializer is INVALID")
        print(f"❌ Errors: {serializer.errors}")
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

@api_view(['PUT'])
@permission_classes([IsAuthenticated, IsAdminUser])
def update_hospital_facility(request, id):
    """Update a hospital facility (admin only)"""
    try:
        facility = HospitalFacility.objects.get(id=id)
    except HospitalFacility.DoesNotExist:
        return Response({"error": "Facility not found"}, status=status.HTTP_404_NOT_FOUND)

    serializer = HospitalFacilitySerializer(facility, data=request.data, partial=True)
    if serializer.is_valid():
        serializer.save()
        return Response(serializer.data)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated, IsAdminUser])
def delete_hospital_facility(request, id):
    """Delete a hospital facility (admin only)"""
    try:
        facility = HospitalFacility.objects.get(id=id)
    except HospitalFacility.DoesNotExist:
        return Response({"error": "Facility not found"}, status=status.HTTP_404_NOT_FOUND)

    facility.delete()
    return Response({"message": "Facility deleted successfully"}, status=status.HTTP_204_NO_CONTENT)



class HealthEducationViewSet(viewsets.ModelViewSet):
    queryset = HealthEducation.objects.filter(is_published=True)
    serializer_class = HealthEducationSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['category', 'level', 'is_featured', 'is_published']
    search_fields = ['title', 'description', 'content', 'author']
    ordering_fields = ['created_at', 'updated_at', 'view_count', 'like_count']

    def get_queryset(self):
        queryset = HealthEducation.objects.all()

        # For admin users, show all materials
        if self.request.user.is_staff:
            return queryset

        # For regular users, only show published materials
        return queryset.filter(is_published=True)

    @action(detail=True, methods=['post'])
    def increment_view(self, request, pk=None):
        education = self.get_object()
        education.view_count += 1
        education.save()
        return Response({'status': 'view count incremented'})

    @action(detail=True, methods=['post'])
    def like(self, request, pk=None):
        education = self.get_object()
        education.like_count += 1
        education.save()
        return Response({'status': 'liked', 'like_count': education.like_count})

    @action(detail=False, methods=['get'])
    def categories(self, request):
        categories = HealthEducation.CATEGORY_CHOICES
        return Response({
            'categories': [{'value': cat[0], 'label': cat[1]} for cat in categories]
        })

    @action(detail=False, methods=['get'])
    def featured(self, request):
        featured = self.get_queryset().filter(is_featured=True).order_by('-created_at')[:6]
        serializer = self.get_serializer(featured, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def by_category(self, request, category=None):
        materials = self.get_queryset().filter(category=category).order_by('-created_at')
        serializer = self.get_serializer(materials, many=True)
        return Response(serializer.data)


# In views.py, add these admin views:

# Staff Views
class AdminStaffView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.is_staff:
            return Response({"error": "Unauthorized"}, status=status.HTTP_403_FORBIDDEN)

        staff = Staff.objects.all().select_related('user', 'department')
        serializer = StaffSerializer(staff, many=True)
        return Response({"staff": serializer.data})


class AdminStaffDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not request.user.is_staff:
            return Response({"error": "Unauthorized"}, status=status.HTTP_403_FORBIDDEN)

        try:
            staff = Staff.objects.get(id=pk)
            serializer = StaffSerializer(staff)
            return Response(serializer.data)
        except Staff.DoesNotExist:
            return Response({"error": "Staff not found"}, status=status.HTTP_404_NOT_FOUND)



class AdminPharmacyDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not request.user.is_staff:
            return Response({"error": "Unauthorized"}, status=status.HTTP_403_FORBIDDEN)

        try:
            pharmacy = Pharmacy.objects.get(id=pk)
            serializer = PharmacySerializer(pharmacy)
            return Response(serializer.data)
        except Pharmacy.DoesNotExist:
            return Response({"error": "Pharmacy not found"}, status=status.HTTP_404_NOT_FOUND)


class AdminPharmacistView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        """Get all pharmacists"""
        try:
            pharmacists = PharmacistProfile.objects.select_related('user', 'pharmacy').all()

            # Serialize the data
            data = []
            for pharmacist in pharmacists:
                pharmacist_data = PharmacistProfileSerializer(pharmacist).data

                # Add user details if available
                if pharmacist.user:
                    pharmacist_data['user_details'] = {
                        'id': pharmacist.user.id,
                        'username': pharmacist.user.username,
                        'email': pharmacist.user.email,
                        'first_name': pharmacist.user.first_name,
                        'last_name': pharmacist.user.last_name,
                        'is_active': pharmacist.user.is_active
                    }

                # Add pharmacy details if available
                if pharmacist.pharmacy:
                    pharmacist_data['pharmacy_details'] = {
                        'id': pharmacist.pharmacy.id,
                        'name': pharmacist.pharmacy.name,
                        'location': pharmacist.pharmacy.location
                    }

                data.append(pharmacist_data)

            return Response({
                'success': True,
                'count': len(data),
                'pharmacists': data
            }, status=status.HTTP_200_OK)

        except Exception as e:
            print(f"❌ Error fetching pharmacists: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def post(self, request):
        """Create new pharmacist with user account"""
        try:
            # Extract user data and pharmacist data
            user_data = {
                'username': request.data.get('username'),
                'email': request.data.get('email'),
                'password': request.data.get('password'),
                'first_name': request.data.get('first_name', ''),
                'last_name': request.data.get('last_name', ''),
                'user_type': 'pharmacist'
            }

            pharmacist_data = {
                'license_number': request.data.get('license_number'),
                'pharmacy': request.data.get('pharmacy_id'),
                'experience': request.data.get('experience', 0),
                'specialization': request.data.get('specialization', ''),
                'is_available': request.data.get('is_available', True),
                'contact_number': request.data.get('contact_number', ''),
                'full_name': request.data.get('full_name', '')
            }

            # 1. Create the user first
            user_serializer = UserSerializer(data=user_data)
            if not user_serializer.is_valid():
                return Response({
                    'success': False,
                    'errors': user_serializer.errors
                }, status=status.HTTP_400_BAD_REQUEST)

            user = user_serializer.save()

            # 2. Create pharmacist profile
            pharmacist_data['user'] = user.id
            pharmacist_serializer = PharmacistProfileSerializer(data=pharmacist_data)

            if pharmacist_serializer.is_valid():
                pharmacist_serializer.save()

                # Add user to pharmacist group
                pharmacist_group, _ = Group.objects.get_or_create(name='Pharmacist')
                user.groups.add(pharmacist_group)

                return Response({
                    'success': True,
                    'message': 'Pharmacist created successfully',
                    'user': UserSerializer(user).data,
                    'pharmacist': pharmacist_serializer.data
                }, status=status.HTTP_201_CREATED)
            else:
                # If pharmacist creation fails, delete the user
                user.delete()
                return Response({
                    'success': False,
                    'errors': pharmacist_serializer.errors
                }, status=status.HTTP_400_BAD_REQUEST)

        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class AdminPharmacistDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get_object(self, pk):
        try:
            return PharmacistProfile.objects.select_related('user', 'pharmacy').get(id=pk)
        except PharmacistProfile.DoesNotExist:
            return None

    def get(self, request, pk):
        try:
            pharmacist = self.get_object(pk)
            if pharmacist is None:
                return Response({
                    'success': False,
                    'error': 'Pharmacist not found'
                }, status=status.HTTP_404_NOT_FOUND)

            serializer = PharmacistProfileSerializer(pharmacist)
            return Response({
                'success': True,
                'pharmacist': serializer.data
            }, status=status.HTTP_200_OK)

        except Exception as e:
            print(f"❌ Error in AdminPharmacistDetailView: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def put(self, request, pk):
        try:
            pharmacist = self.get_object(pk)
            if pharmacist is None:
                return Response({
                    'success': False,
                    'error': 'Pharmacist not found'
                }, status=status.HTTP_404_NOT_FOUND)

            serializer = PharmacistProfileSerializer(pharmacist, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response({
                    'success': True,
                    'message': 'Pharmacist updated successfully',
                    'pharmacist': serializer.data
                }, status=status.HTTP_200_OK)
            else:
                return Response({
                    'success': False,
                    'errors': serializer.errors
                }, status=status.HTTP_400_BAD_REQUEST)

        except Exception as e:
            print(f"❌ Error updating pharmacist: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def delete(self, request, pk):
        try:
            pharmacist = self.get_object(pk)
            if pharmacist is None:
                return Response({
                    'success': False,
                    'error': 'Pharmacist not found'
                }, status=status.HTTP_404_NOT_FOUND)

            pharmacist.delete()
            return Response({
                'success': True,
                'message': 'Pharmacist deleted successfully'
            }, status=status.HTTP_204_NO_CONTENT)

        except Exception as e:
            print(f"❌ Error deleting pharmacist: {str(e)}")
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# In views.py - Update DoctorMedicinesView
class DoctorMedicinesView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            # Get the doctor's profile to verify
            doctor_profile = DoctorProfile.objects.filter(user=request.user).first()

            if not doctor_profile:
                # User is not a doctor, fall back to general medicines
                medicines = Medicine.objects.filter(is_available=True, quantity__gt=0)
            else:
                # User is a doctor
                medicines = Medicine.objects.filter(is_available=True, quantity__gt=0)

            # Apply search filter
            search = request.query_params.get('search', '')
            if search:
                medicines = medicines.filter(
                    Q(name__icontains=search) |
                    Q(generic_name__icontains=search) |
                    Q(brand__icontains=search)
                )

            # Apply category filter
            category = request.query_params.get('category', '')
            if category and category != 'all':
                medicines = medicines.filter(category=category)

            # Apply specialization filter
            specialization = request.query_params.get('specialization', '')
            if specialization and specialization != 'all':
                medicines = medicines.filter(specialization=specialization)

            # Order by name
            medicines = medicines.order_by('name')

            serializer = MedicineSerializer(medicines, many=True)

            return Response({
                'success': True,
                'count': medicines.count(),
                'medicines': serializer.data
            }, status=200)

        except Exception as e:
            print(f"Error in DoctorMedicinesView: {str(e)}")
            return Response({
                'success': False,
                'error': str(e),
                'medicines': []
            }, status=200)  # Return 200 with empty array instead of 500


from rest_framework.decorators import api_view
from rest_framework.response import Response
from django.contrib.auth.models import User


@api_view(['POST'])
def simple_login_test(request):
    """Accept ANY login for testing"""
    username = request.data.get('username', 'guest')

    # Create or get user
    user, created = User.objects.get_or_create(
        username=username,
        defaults={
            'email': f'{username}@example.com',
            'is_active': True
        }
    )

    # Set a password if new user
    if created:
        user.set_password('123456')
        user.save()

    return Response({
        'success': True,
        'message': 'Login successful!',
        'token': 'test-jwt-token-' + username,
        'user': {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'full_name': user.username,
            'user_type': 'patient'
        }
    })




# Add this function
def api_home(request):
    return JsonResponse({
        'message': 'E-Hospitality API is running',
        'version': '1.0',
        'endpoints': {
            'api': '/api/',
            'admin': '/admin/',
            'docs': '/swagger/'
        }
    })

