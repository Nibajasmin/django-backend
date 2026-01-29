# backend/core/admin.py

# Django core imports
from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserCreationForm, UserChangeForm
from django.utils.html import format_html
from django.urls import reverse, path
from django.http import HttpResponse, JsonResponse
from django.db.models import Sum, Count, Q, Avg
from django.utils import timezone

from django.shortcuts import redirect

# Translation imports
from django.utils.translation import gettext_lazy as _

# Python standard library imports
from datetime import datetime, timedelta
import json
import uuid
from datetime import date

# Django REST Framework imports
try:
    from rest_framework.views import APIView
    from rest_framework.response import Response
    from rest_framework import status
    from rest_framework.permissions import IsAuthenticated
except ImportError:
    pass

# JWT Authentication
try:
    from rest_framework_simplejwt.authentication import JWTAuthentication
except ImportError:
    pass

# Local model imports - IMPORTANT: Make sure User is imported
from .models import User  # Explicit import for User model
from .models import (
    Department, MedicalRecord, Billing, HealthEducation,
    Appointment, Pharmacy, Medicine,
    PharmacistProfile, DoctorProfile, PatientProfile, Prescription,
    HospitalFacility, Resource, Staff
)
from django.contrib.auth.models import Group


# ==================== CUSTOM FORMS ====================

class CustomUserCreationForm(forms.ModelForm):
    USER_TYPE_CHOICES = [
        ('patient', 'Patient'),
        ('doctor', 'Doctor'),
        ('staff', 'Staff'),
        ('admin', 'Admin'),
        ('pharmacist', 'Pharmacist'),
    ]

    user_type = forms.ChoiceField(
        choices=USER_TYPE_CHOICES,
        label='User Type',
        help_text='Select the type of user'
    )

    password1 = forms.CharField(
        label='Password',
        widget=forms.PasswordInput,
        help_text="Enter a strong password"
    )

    password2 = forms.CharField(
        label='Password confirmation',
        widget=forms.PasswordInput,
        help_text="Enter the same password as above, for verification."
    )

    department = forms.ModelChoiceField(
        queryset=Department.objects.all(),
        required=False,
        label='Primary Department',
        help_text='Select department for this doctor'
    )

    # Add specialization field for doctors
    doctor_specialization = forms.ChoiceField(
        choices=DoctorProfile.SPECIALIZATION_CHOICES,
        required=False,
        label='Doctor Specialization',
        help_text='Select specialization for doctor'
    )

    class Meta:
        model = User
        fields = ('username', 'email', 'user_type', 'department', 'doctor_specialization')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Show/hide fields based on user type
        if 'user_type' in self.data:
            user_type = self.data.get('user_type')
            if user_type == 'doctor':
                self.fields['department'].required = True
                self.fields['doctor_specialization'].required = True
            else:
                self.fields['department'].required = False
                self.fields['doctor_specialization'].required = False

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])

        if commit:
            user.save()
            user_type = self.cleaned_data.get('user_type')
            department = self.cleaned_data.get('department')
            specialization = self.cleaned_data.get('doctor_specialization')

            # Assign to appropriate group
            if user_type == 'doctor':
                group, created = Group.objects.get_or_create(name='Doctor')
                user.groups.add(group)

                # Check if doctor profile already exists
                if not hasattr(user, 'doctor_profile'):
                    # Find department based on specialization if not provided
                    if not department and specialization:
                        try:
                            department = Department.objects.get(name=specialization)
                        except Department.DoesNotExist:
                            # Create department if it doesn't exist
                            department = Department.objects.create(
                                name=specialization,
                                description=f'{specialization} Department',
                                is_active=True
                            )

                    DoctorProfile.objects.create(
                        user=user,
                        years_of_experience=0,
                        specialization=specialization or 'General Practitioner',
                        qualification='MBBS',
                        consultation_fee=500.00,
                        bio='Bio not yet added',
                        is_available=True,
                        working_days='Monday-Friday',
                        working_hours='9:00 AM - 5:00 PM',
                        department=department
                    )

    class Meta:
        model = User
        fields = ('username', 'email', 'user_type')

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise forms.ValidationError("Passwords don't match")
        return password2

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])

        if commit:
            user.save()
            user_type = self.cleaned_data.get('user_type')

            # Assign to appropriate group
            if user_type == 'doctor':
                group, created = Group.objects.get_or_create(name='Doctor')
                user.groups.add(group)
                # Check if doctor profile already exists
                if not hasattr(user, 'doctor_profile'):
                    DoctorProfile.objects.create(
                        user=user,
                        years_of_experience=0,
                        specialization='General Practitioner',
                        qualification='MBBS',
                        consultation_fee=500.00,
                        bio='Bio not yet added',
                        is_available=True,
                        working_days='Monday-Friday',
                        working_hours='9:00 AM - 5:00 PM'
                    )
            elif user_type == 'patient':
                group, created = Group.objects.get_or_create(name='Patient')
                user.groups.add(group)
                # Check if patient profile already exists
                if not hasattr(user, 'patient_profile'):
                    default_dob = date(date.today().year - 30, 1, 1)
                    PatientProfile.objects.create(
                        user=user,
                        full_name=f"{user.first_name} {user.last_name}".strip() or user.username,
                        date_of_birth=default_dob,
                        gender='Other',
                        emergency_contact='000-000-0000',
                        emergency_contact_name='Not set',
                        address='Address not provided',
                        allergies='None',
                        chronic_conditions='None'
                    )
            elif user_type == 'admin':
                group, created = Group.objects.get_or_create(name='Admin')
                user.groups.add(group)
                user.is_staff = True
                user.is_superuser = True
                user.save()
            elif user_type == 'staff':
                group, created = Group.objects.get_or_create(name='Staff')
                user.groups.add(group)
                user.is_staff = True
                user.save()
                # You might want to create a Staff profile here if needed
            elif user_type == 'pharmacist':
                group, created = Group.objects.get_or_create(name='Pharmacist')
                user.groups.add(group)
                user.is_staff = True
                user.save()

                pharmacy = Pharmacy.objects.filter(is_active=True).first()
                if not pharmacy:
                    pharmacy = Pharmacy.objects.create(
                        name="Hospital Pharmacy",
                        location="Main Building, Ground Floor",
                        phone="+91-XXXXXXXXXX",
                        email="pharmacy@hospital.com",
                        is_active=True
                    )

                # Check if pharmacist profile already exists
                if not hasattr(user, 'pharmacist_profile'):
                    PharmacistProfile.objects.create(
                        user=user,
                        full_name=f"{user.first_name} {user.last_name}".strip() or user.username,
                        pharmacy=pharmacy,
                        license_number=f"PHARM-{uuid.uuid4().hex[:8].upper()}",
                        experience=0,
                        specialization='General Pharmacy',
                        is_available=True
                    )

        return user


class CustomUserChangeForm(forms.ModelForm):
    user_type = forms.ChoiceField(
        choices=[
            ('patient', 'Patient'),
            ('doctor', 'Doctor'),
            ('staff', 'Staff'),
            ('admin', 'Admin'),
            ('pharmacist', 'Pharmacist'),
        ],
        label='User Type',
        required=False
    )

    class Meta:
        model = User
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            if self.instance.groups.filter(name='Doctor').exists():
                self.fields['user_type'].initial = 'doctor'
            elif self.instance.groups.filter(name='Patient').exists():
                self.fields['user_type'].initial = 'patient'
            elif self.instance.groups.filter(name='Admin').exists():
                self.fields['user_type'].initial = 'admin'
            elif self.instance.groups.filter(name='Staff').exists():
                self.fields['user_type'].initial = 'staff'
            elif self.instance.groups.filter(name='Pharmacist').exists():
                self.fields['user_type'].initial = 'pharmacist'

            # Disable user_type field if profile exists
            if (hasattr(self.instance, 'doctor_profile') or
                    hasattr(self.instance, 'patient_profile') or
                    hasattr(self.instance, 'pharmacist_profile') or
                    hasattr(self.instance, 'staff')):
                self.fields['user_type'].disabled = True
                self.fields['user_type'].help_text = "User type cannot be changed once profile is created"


# ==================== INLINE ADMINS ====================

class DoctorProfileInline(admin.StackedInline):
    model = DoctorProfile
    can_delete = False
    verbose_name_plural = 'Doctor Professional Details'
    fk_name = 'user'

    fieldsets = (
        ('Professional Information', {
            'fields': ('specialization', 'qualification', 'years_of_experience')
        }),
        ('Practice Details', {
            'fields': ('consultation_fee', 'is_available')
        }),
        ('Schedule', {
            'fields': ('working_days', 'working_hours'),
            'classes': ('collapse',)
        }),
        ('Bio', {
            'fields': ('bio',),
            'classes': ('collapse',)
        }),
    )


class PatientProfileInline(admin.StackedInline):
    model = PatientProfile
    can_delete = False
    verbose_name_plural = 'Patient Health Details'
    fk_name = 'user'
    readonly_fields = ('age_display', 'bmi_display')

    def age_display(self, obj):
        if obj.date_of_birth:
            today = date.today()
            age = today.year - obj.date_of_birth.year
            if (today.month, today.day) < (obj.date_of_birth.month, obj.date_of_birth.day):
                age -= 1
            return f'{age} years'
        return 'Not specified'

    age_display.short_description = 'Age'

    def bmi_display(self, obj):
        if obj.height and obj.weight:
            try:
                height_in_m = float(obj.height) / 100
                bmi = float(obj.weight) / (height_in_m ** 2)
                return f'{bmi:.1f}'
            except (ValueError, TypeError):
                return 'Invalid data'
        return 'Not available'

    bmi_display.short_description = 'BMI'

    fieldsets = (
        ('Basic Information', {
            'fields': ('full_name',)
        }),
        ('Personal Information', {
            'fields': ('date_of_birth', 'age_display', 'gender', 'blood_group')
        }),
        ('Physical Attributes', {
            'fields': ('height', 'weight', 'bmi_display'),
        }),
        ('Medical Information', {
            'fields': ('allergies', 'chronic_conditions')
        }),
        ('Contact & Insurance', {
            'fields': ('contact_number', 'emergency_contact_name', 'emergency_contact', 'address',
                       'insurance_provider', 'insurance_policy_number'),
            'classes': ('collapse',)
        }),
    )


class PharmacistProfileInline(admin.StackedInline):
    model = PharmacistProfile
    can_delete = False
    verbose_name_plural = 'Pharmacist Professional Details'
    fk_name = 'user'
    raw_id_fields = ('pharmacy',)

    fieldsets = (
        ('Basic Information', {
            'fields': ('full_name',)
        }),
        ('Professional Information', {
            'fields': ('license_number', 'pharmacy', 'experience', 'specialization')
        }),
        ('Contact Information', {
            'fields': ('contact_number',),
            'classes': ('collapse',)
        }),
        ('Availability', {
            'fields': ('is_available',),
            'classes': ('collapse',)
        }),
    )


# ==================== CUSTOM USER ADMIN ====================

class CustomUserAdmin(UserAdmin):
    form = CustomUserChangeForm
    add_form = CustomUserCreationForm

    fieldsets = (
        (None, {'fields': ('username', 'password', 'user_type')}),
        (_('Personal info'), {'fields': ('first_name', 'last_name', 'email')}),
        (_('Permissions'), {
            'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions'),
        }),
        (_('Important dates'), {'fields': ('last_login', 'date_joined')}),
    )

    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('username', 'email', 'user_type', 'department', 'doctor_specialization', 'password1', 'password2'),
        }),
    )

    list_display = ('username', 'email', 'first_name', 'last_name', 'is_staff', 'get_user_type')
    list_filter = ('groups', 'is_staff', 'is_superuser', 'is_active')
    search_fields = ('username', 'first_name', 'last_name', 'email')
    ordering = ('username',)

    def get_user_type(self, obj):
        if obj.groups.filter(name='Doctor').exists():
            return "Doctor"
        elif obj.groups.filter(name='Patient').exists():
            return "Patient"
        elif obj.groups.filter(name='Admin').exists():
            return "Admin"
        elif obj.groups.filter(name='Staff').exists():
            return "Staff"
        elif obj.groups.filter(name='Pharmacist').exists():
            return "Pharmacist"
        return "Unknown"

    get_user_type.short_description = 'User Type'

    def get_inlines(self, request, obj=None):
        if obj and obj.groups.filter(name='Doctor').exists():
            return [DoctorProfileInline]
        elif obj and obj.groups.filter(name='Patient').exists():
            return [PatientProfileInline]
        elif obj and obj.groups.filter(name='Pharmacist').exists():
            return [PharmacistProfileInline]
        return []

    def save_model(self, request, obj, form, change):
        if not change:
            if isinstance(form, CustomUserCreationForm):
                form.save()
                return
            else:
                obj.set_password(form.cleaned_data.get('password1', User.objects.make_random_password()))
                super().save_model(request, obj, form, change)

                user_type = form.cleaned_data.get('user_type')
                if user_type == 'doctor':
                    group, created = Group.objects.get_or_create(name='Doctor')
                    obj.groups.add(group)
                    if not hasattr(obj, 'doctor_profile'):
                        DoctorProfile.objects.create(
                            user=obj,
                            years_of_experience=0,
                            specialization='General Practitioner',
                            qualification='MBBS',
                            consultation_fee=500.00,
                            bio='Bio not yet added',
                            is_available=True,
                            working_days='Monday-Friday',
                            working_hours='9:00 AM - 5:00 PM'
                        )
                elif user_type == 'patient':
                    group, created = Group.objects.get_or_create(name='Patient')
                    obj.groups.add(group)
                    if not hasattr(obj, 'patient_profile'):
                        default_dob = date(date.today().year - 30, 1, 1)
                        PatientProfile.objects.create(
                            user=obj,
                            full_name=f"{obj.first_name} {obj.last_name}".strip() or obj.username,
                            date_of_birth=default_dob,
                            gender='Other',
                            emergency_contact='000-000-0000',
                            emergency_contact_name='Not set',
                            address='Address not provided',
                            allergies='None',
                            chronic_conditions='None'
                        )
                elif user_type == 'pharmacist':
                    group, created = Group.objects.get_or_create(name='Pharmacist')
                    obj.groups.add(group)
                    obj.is_staff = True
                    obj.save()

                    pharmacy = Pharmacy.objects.filter(is_active=True).first()
                    if not pharmacy:
                        pharmacy = Pharmacy.objects.create(
                            name="Hospital Pharmacy",
                            location="Main Building, Ground Floor",
                            phone="+91-XXXXXXXXXX",
                            email="pharmacy@hospital.com",
                            is_active=True
                        )

                    if not hasattr(obj, 'pharmacist_profile'):
                        PharmacistProfile.objects.create(
                            user=obj,
                            full_name=f"{obj.first_name} {obj.last_name}".strip() or obj.username,
                            pharmacy=pharmacy,
                            license_number=f"PHARM-{uuid.uuid4().hex[:8].upper()}",
                            experience=0,
                            specialization='General Pharmacy',
                            is_available=True
                        )
                return

        super().save_model(request, obj, form, change)

        if 'user_type' in form.cleaned_data and not form.fields['user_type'].disabled:
            new_type = form.cleaned_data['user_type']
            obj.groups.clear()

            if new_type == 'doctor':
                group, created = Group.objects.get_or_create(name='Doctor')
                obj.groups.add(group)
                DoctorProfile.objects.get_or_create(
                    user=obj,
                    defaults={
                        'years_of_experience': 0,
                        'specialization': 'General Practitioner',
                        'qualification': 'MBBS',
                        'consultation_fee': 500.00,
                        'bio': 'Bio not yet added',
                        'is_available': True,
                        'working_days': 'Monday-Friday',
                        'working_hours': '9:00 AM - 5:00 PM'
                    }
                )
                # Delete other profiles
                for profile_type in ['patient_profile', 'pharmacist_profile']:
                    if hasattr(obj, profile_type):
                        getattr(obj, profile_type).delete()
            elif new_type == 'patient':
                group, created = Group.objects.get_or_create(name='Patient')
                obj.groups.add(group)
                default_dob = date(date.today().year - 30, 1, 1)
                PatientProfile.objects.get_or_create(
                    user=obj,
                    defaults={
                        'full_name': f"{obj.first_name} {obj.last_name}".strip() or obj.username,
                        'date_of_birth': default_dob,
                        'gender': 'Other',
                        'emergency_contact': '000-000-0000',
                        'emergency_contact_name': 'Not set',
                        'address': 'Address not provided',
                        'allergies': 'None',
                        'chronic_conditions': 'None'
                    }
                )
                # Delete other profiles
                for profile_type in ['doctor_profile', 'pharmacist_profile']:
                    if hasattr(obj, profile_type):
                        getattr(obj, profile_type).delete()
            elif new_type == 'admin':
                group, created = Group.objects.get_or_create(name='Admin')
                obj.groups.add(group)
                obj.is_staff = True
                obj.is_superuser = True
                obj.save()
                # Delete other profiles
                for profile_type in ['doctor_profile', 'patient_profile', 'pharmacist_profile']:
                    if hasattr(obj, profile_type):
                        getattr(obj, profile_type).delete()
            elif new_type == 'staff':
                group, created = Group.objects.get_or_create(name='Staff')
                obj.groups.add(group)
                obj.is_staff = True
                obj.save()
                # Delete other profiles
                for profile_type in ['doctor_profile', 'patient_profile', 'pharmacist_profile']:
                    if hasattr(obj, profile_type):
                        getattr(obj, profile_type).delete()
            elif new_type == 'pharmacist':
                group, created = Group.objects.get_or_create(name='Pharmacist')
                obj.groups.add(group)
                obj.is_staff = True
                obj.save()

                pharmacy = Pharmacy.objects.filter(is_active=True).first()
                if not pharmacy:
                    pharmacy = Pharmacy.objects.create(
                        name="Hospital Pharmacy",
                        location="Main Building, Ground Floor",
                        phone="+91-XXXXXXXXXX",
                        email="pharmacy@hospital.com",
                        is_active=True
                    )

                PharmacistProfile.objects.get_or_create(
                    user=obj,
                    defaults={
                        'full_name': f"{obj.first_name} {obj.last_name}".strip() or obj.username,
                        'pharmacy': pharmacy,
                        'license_number': f"PHARM-{uuid.uuid4().hex[:8].upper()}",
                        'experience': 0,
                        'specialization': 'General Pharmacy',
                        'is_available': True
                    }
                )
                # Delete other profiles
                for profile_type in ['doctor_profile', 'patient_profile']:
                    if hasattr(obj, profile_type):
                        getattr(obj, profile_type).delete()


# ==================== CREATE GROUPS ====================

def create_groups(sender, **kwargs):
    groups = ['Admin', 'Doctor', 'Patient', 'Staff', 'Pharmacist']
    for group_name in groups:
        Group.objects.get_or_create(name=group_name)


from django.db.models.signals import post_migrate

post_migrate.connect(create_groups, sender=admin.site.__class__)

try:
    create_groups(None)
except:
    pass

# Unregister default User admin if it was registered
try:
    from django.contrib.auth.models import User as AuthUser

    admin.site.unregister(AuthUser)
except:
    pass

# Register User with custom admin
admin.site.register(User, CustomUserAdmin)


# ==================== DEPARTMENT ADMIN ====================

@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'head_of_department_display',
        'doctor_count_display',
        'staff_count_display',
        'is_active',
        'location_display'
    )
    list_filter = ('is_active', 'name')
    search_fields = ('name', 'description', 'location', 'head_of_department__full_name')
    list_editable = ('is_active',)
    readonly_fields = (
        'doctor_count_display',
        'staff_count_display',
        'available_beds',
        'total_doctors',
        'total_staff',
        'created_at',
        'updated_at',
        'doctors_list_display'
    )
    raw_id_fields = ('head_of_department',)

    # FIXED: Remove the problematic conditional logic
    fieldsets = (
        ('Basic Information', {
            'fields': ('name', 'description', 'head_of_department', 'is_active')
        }),
        ('Contact Information', {
            'fields': ('phone', 'email', 'location', 'floor', 'room_number', 'opening_hours')
        }),
        ('Department Statistics', {
            'fields': ('total_beds', 'available_beds', 'total_doctors', 'total_staff')
        }),
        ('Doctors in Department', {
            'fields': ('doctor_count_display', 'doctors_list_display'),
            'classes': ('wide', 'collapse')  # Always collapse by default
        }),
        ('System Information', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    # Custom actions
    actions = ['activate_departments', 'deactivate_departments', 'update_statistics']

    def head_of_department_display(self, obj):
        if obj.head_of_department:
            url = reverse('admin:core_doctorprofile_change', args=[obj.head_of_department.id])
            return format_html('<a href="{}">{}</a>', url, obj.head_of_department.full_name)
        return "Not Assigned"

    head_of_department_display.short_description = 'Head of Department'

    def doctor_count_display(self, obj):
        count = obj.doctor_count
        url = reverse('admin:core_doctorprofile_changelist') + f'?department__id__exact={obj.id}'
        return format_html('<a href="{}">{} Doctors</a>', url, count)

    doctor_count_display.short_description = 'Doctors'

    def staff_count_display(self, obj):
        count = obj.staff_count
        url = reverse('admin:core_staff_changelist') + f'?department__id__exact={obj.id}'
        return format_html('<a href="{}">{} Staff</a>', url, count)

    staff_count_display.short_description = 'Staff'

    def location_display(self, obj):
        if obj.location:
            return f"{obj.location} {obj.floor if obj.floor else ''}".strip()
        return "-"

    location_display.short_description = 'Location'

    def doctors_list_display(self, obj):
        """Display clickable list of doctors in this department"""
        doctors = obj.get_doctors()
        if not doctors:
            return "No doctors assigned to this department"

        html = '<div style="max-height: 400px; overflow-y: auto;">'
        html += '<table style="width: 100%; border-collapse: collapse; font-size: 14px;">'
        html += '<thead><tr style="background: #e0e0e0;">'
        html += '<th style="padding: 10px; text-align: left; border-bottom: 2px solid #ccc;">Doctor</th>'
        html += '<th style="padding: 10px; text-align: left; border-bottom: 2px solid #ccc;">Specialization</th>'
        html += '<th style="padding: 10px; text-align: left; border-bottom: 2px solid #ccc;">Experience</th>'
        html += '<th style="padding: 10px; text-align: left; border-bottom: 2px solid #ccc;">Status</th>'
        html += '<th style="padding: 10px; text-align: left; border-bottom: 2px solid #ccc;">Actions</th>'
        html += '</tr></thead><tbody>'

        for doctor in doctors:
            url = reverse('admin:core_doctorprofile_change', args=[doctor.id])
            status_color = 'green' if doctor.is_available else 'red'
            status_text = '✅ Available' if doctor.is_available else '❌ Not Available'

            html += f'<tr style="border-bottom: 1px solid #eee; background: {"#f9f9f9" if not doctor.is_available else "white"};">'
            html += f'<td style="padding: 8px;"><a href="{url}" style="font-weight: bold;">Dr. {doctor.full_name}</a></td>'
            html += f'<td style="padding: 8px;">{doctor.specialization}</td>'
            html += f'<td style="padding: 8px;">{doctor.experience}</td>'
            html += f'<td style="padding: 8px; color: {status_color};">{status_text}</td>'
            html += f'<td style="padding: 8px;"><a href="{url}" class="button" style="background: #417690; color: white; padding: 5px 10px; text-decoration: none; border-radius: 3px;">Edit</a></td>'
            html += '</tr>'

        html += '</tbody></table></div>'
        return format_html(html)

    doctors_list_display.short_description = 'Doctors in This Department'

    def changelist_view(self, request, extra_context=None):
        # Add department statistics to context
        extra_context = extra_context or {}
        extra_context['total_departments'] = Department.objects.count()
        extra_context['active_departments'] = Department.objects.filter(is_active=True).count()
        extra_context['departments_with_heads'] = Department.objects.filter(head_of_department__isnull=False).count()

        # Calculate total doctors across all departments
        total_doctors = DoctorProfile.objects.count()
        doctors_with_department = DoctorProfile.objects.filter(department__isnull=False).count()
        extra_context['total_doctors'] = total_doctors
        extra_context['doctors_with_department'] = doctors_with_department

        return super().changelist_view(request, extra_context=extra_context)

    def change_view(self, request, object_id, form_url='', extra_context=None):
        # Add custom context for change view
        extra_context = extra_context or {}
        department = Department.objects.get(id=object_id)

        # Get doctors in this department
        doctors = department.get_doctors()
        extra_context['doctors'] = doctors
        extra_context['doctor_count'] = doctors.count()
        extra_context['active_doctors'] = doctors.filter(is_available=True, is_active=True).count()

        # Get staff in this department
        staff_members = Staff.objects.filter(department=department)
        extra_context['staff_members'] = staff_members
        extra_context['staff_count'] = staff_members.count()

        # Get facilities in this department
        facilities = HospitalFacility.objects.filter(department=department)
        extra_context['facilities'] = facilities
        extra_context['facility_count'] = facilities.count()

        return super().change_view(request, object_id, form_url, extra_context=extra_context)

    # Custom actions
    @admin.action(description='Activate selected departments')
    def activate_departments(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} departments activated.')

    @admin.action(description='Deactivate selected departments')
    def deactivate_departments(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} departments deactivated.')

    @admin.action(description='Update statistics for selected departments')
    def update_statistics(self, request, queryset):
        for department in queryset:
            department.update_statistics()
        self.message_user(request, f'Statistics updated for {queryset.count()} departments.')

    def response_change(self, request, obj):
        """Handle custom actions in change form"""
        if "_update_stats" in request.POST:
            obj.update_statistics()
            self.message_user(request, "Department statistics updated successfully.")
            return redirect(request.path)

        if "_view_doctors" in request.POST:
            # Redirect to doctors list filtered by this department
            url = reverse('admin:core_doctorprofile_changelist') + f'?department__id__exact={obj.id}'
            return redirect(url)

        return super().response_change(request, obj)


@admin.register(MedicalRecord)
class MedicalRecordAdmin(admin.ModelAdmin):
    list_display = ('title', 'patient', 'doctor', 'date')
    search_fields = ('title', 'patient__full_name', 'doctor__full_name', 'description')
    raw_id_fields = ('patient', 'doctor')


@admin.register(Billing)
class BillingAdmin(admin.ModelAdmin):
    list_display = ('billing_id', 'patient', 'get_billing_type', 'get_total_amount', 'get_related_entity',
                    'status', 'due_date', 'paid_date', 'payment_method', 'created_at')
    list_filter = ('status', 'billing_type', 'due_date', 'payment_method', 'created_at')
    search_fields = ('billing_id', 'patient__full_name', 'patient__patient_id',
                     'description', 'appointment__appointment_id',
                     'prescription__prescription_id')
    list_editable = ('status',)
    readonly_fields = ('billing_id', 'total_amount', 'created_at', 'updated_at')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)
    actions = ['mark_as_paid']

    fieldsets = (
        ('Basic Information', {
            'fields': ('billing_id', 'patient', 'billing_type', 'status')
        }),
        ('Financial Details', {
            'fields': ('amount', 'tax', 'discount', 'total_amount', 'payment_method')
        }),
        ('Related Entities', {
            'fields': ('appointment', 'prescription'),
            'classes': ('collapse',)
        }),
        ('Dates', {
            'fields': ('issue_date', 'due_date', 'paid_date')
        }),
        ('Description & Items', {
            'fields': ('description', 'items', 'metadata'),
            'classes': ('collapse',)
        }),
        ('System Information', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    def get_total_amount(self, obj):
        return f"₹{obj.total_amount:.2f}"

    get_total_amount.short_description = 'Total Amount'

    def get_billing_type(self, obj):
        return obj.get_billing_type_display()

    get_billing_type.short_description = 'Type'

    def get_related_entity(self, obj):
        """Display related appointment or prescription"""
        if obj.appointment:
            return format_html(
                '<a href="{}">Appointment #{}</a>',
                reverse('admin:core_appointment_change', args=[obj.appointment.id]),
                obj.appointment.appointment_id
            )
        elif obj.prescription:
            return format_html(
                '<a href="{}">Prescription #{}</a>',
                reverse('admin:core_prescription_change', args=[obj.prescription.id]),
                obj.prescription.prescription_id
            )
        return "None"

    get_related_entity.short_description = 'Related To'


    def get_prescription_info(self, obj):
        """Display prescription information in billing list"""
        if obj.prescription:
            return format_html(
                '<a href="{}">Prescription #{}</a><br/><small>{}</small>',
                reverse('admin:core_prescription_change', args=[obj.prescription.id]),
                obj.prescription.prescription_id,
                obj.prescription.diagnosis[:50] if obj.prescription.diagnosis else 'No diagnosis'
            )
        return "-"

    get_prescription_info.short_description = 'Prescription'

    @admin.action(description='Mark selected bills as paid')
    def mark_as_paid(self, request, queryset):
        updated = queryset.update(status='paid', paid_date=timezone.now().date())
        self.message_user(request, f'{updated} bills marked as paid.')




@admin.register(HealthEducation)
class HealthEducationAdmin(admin.ModelAdmin):
    list_display = ('title', 'is_published', 'created_at')
    list_filter = ('is_published', 'created_at')
    search_fields = ('title', 'content')



@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ('appointment_id', 'patient', 'doctor', 'appointment_date',
                    'appointment_time', 'status', 'consultation_fee')
    list_filter = ('status', 'appointment_date', 'doctor')
    search_fields = ('appointment_id', 'patient__full_name', 'doctor__full_name', 'reason')
    readonly_fields = ('appointment_id', 'created_at', 'updated_at')
    list_editable = ('status',)

    def consultation_fee(self, obj):
        if obj.doctor and hasattr(obj.doctor, 'consultation_fee'):
            return f"₹{obj.doctor.consultation_fee}"
        return "₹500.00"

    consultation_fee.short_description = 'Fee'

    fieldsets = (
        ('Basic Information', {
            'fields': ('appointment_id', 'patient', 'doctor')
        }),
        ('Appointment Details', {
            'fields': ('appointment_date', 'appointment_time', 'reason',
                       'symptoms', 'duration', 'status')
        }),
        ('Notes', {
            'fields': ('notes',),
            'classes': ('collapse',)
        }),
        ('System Fields', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    actions = ['create_missing_appointment_bills']



    @admin.action(description='Create missing bills for selected appointments')
    def create_missing_appointment_bills(self, request, queryset):
        """Create billing for appointments without bills - WITH DUPLICATE CHECK"""
        created = 0
        skipped = 0
        duplicate_prevented = 0

        for appointment in queryset:
            # DOUBLE CHECK: Check if billing already exists
            existing_billing = Billing.objects.filter(
                appointment=appointment,
                billing_type='appointment'
            ).exists()

            if existing_billing:
                self.message_user(
                    request,
                    f"⚠️ Appointment {appointment.appointment_id} already has a bill",
                    level='WARNING'
                )
                duplicate_prevented += 1
                skipped += 1
                continue

            if not appointment.doctor:
                self.message_user(
                    request,
                    f"❌ Appointment {appointment.appointment_id} has no doctor assigned",
                    level='ERROR'
                )
                skipped += 1
                continue

            try:
                # Let the signal handle it
                # Just save the appointment to trigger the signal
                appointment.save()
                created += 1
                self.message_user(
                    request,
                    f"✅ Created bill for appointment {appointment.appointment_id}",
                    level='SUCCESS'
                )

            except Exception as e:
                self.message_user(
                    request,
                    f"❌ Error for appointment {appointment.appointment_id}: {str(e)}",
                    level='ERROR'
                )

        self.message_user(
            request,
            f"✅ Created {created} bills, ⚠️ Skipped {skipped}, 🔒 Prevented {duplicate_prevented} duplicates"
        )

@admin.register(Pharmacy)
class PharmacyAdmin(admin.ModelAdmin):
    list_display = ('name', 'location', 'phone', 'in_charge', 'is_active', 'created_at')
    list_filter = ('is_active', 'created_at')
    search_fields = ('name', 'location', 'phone', 'in_charge', 'contact_person')
    list_editable = ('is_active',)
    ordering = ('name',)


@admin.register(Medicine)
class MedicineAdmin(admin.ModelAdmin):
    list_display = (
        'name', 'generic_name', 'category', 'specialization_display',
        'strength', 'quantity', 'unit_price', 'pharmacy', 'is_available',
        'needs_reorder_display', 'expiry_date_display'
    )
    list_filter = ('category', 'specialization', 'is_available', 'requires_prescription', 'pharmacy')
    search_fields = ('name', 'generic_name', 'brand', 'description')
    list_editable = ('quantity', 'unit_price', 'is_available')
    readonly_fields = ('needs_reorder_display', 'total_value_display', 'medicine_id', 'expiry_date_display_admin')
    raw_id_fields = ('pharmacy',)

    fieldsets = (
        ('Basic Information', {
            'fields': ('name', 'generic_name', 'brand', 'pharmacy')
        }),
        ('Medical Details', {
            'fields': ('category', 'specialization', 'strength', 'form', 'requires_prescription')
        }),
        ('Inventory & Pricing', {
            'fields': ('quantity', 'unit_price', 'reorder_level', 'expiry_date', 'batch_number')
        }),
        ('Medical Information', {
            'fields': ('description', 'side_effects', 'precautions'),
            'classes': ('collapse',)
        }),
        ('Status', {
            'fields': ('is_available',)
        }),
    )

    def specialization_display(self, obj):
        return obj.get_specialization_display()

    specialization_display.short_description = 'Specialization'

    def needs_reorder_display(self, obj):
        return obj.needs_reorder

    needs_reorder_display.short_description = 'Needs Reorder'
    needs_reorder_display.boolean = True

    def total_value_display(self, obj):
        return f"₹{obj.total_value:.2f}"

    total_value_display.short_description = 'Total Value'

    def expiry_date_display(self, obj):
        if obj.expiry_date:
            return obj.expiry_date.strftime('%d-%m-%Y')
        return "Not set"

    expiry_date_display.short_description = 'Expiry Date'

    def expiry_date_display_admin(self, obj):
        return self.expiry_date_display(obj)


@admin.register(PharmacistProfile)
class PharmacistProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'full_name', 'license_number', 'pharmacy', 'experience', 'is_available')
    list_filter = ('is_available', 'pharmacy', 'experience')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'license_number', 'full_name')
    raw_id_fields = ('user', 'pharmacy')
    list_editable = ('is_available',)
    readonly_fields = ('created_at',)

    fieldsets = (
        ('Personal Information', {
            'fields': ('user', 'full_name', 'license_number', 'contact_number')
        }),
        ('Professional Details', {
            'fields': ('pharmacy', 'experience', 'specialization', 'is_available')
        }),
        ('Timestamps', {
            'fields': ('created_at',),
            'classes': ('collapse',)
        }),
    )


# backend/core/admin.py - Update DoctorProfileAdmin

# backend/core/admin.py

@admin.register(DoctorProfile)
class DoctorProfileAdmin(admin.ModelAdmin):
    list_display = (
        'full_name',
        'specialization',
        'display_experience',
        'department_link',
        'consultation_fee',
        'is_available',
        'is_active'
    )

    list_filter = (
        'specialization',
        'is_available',
        'is_active',
        'department',
        'years_of_experience'
    )

    search_fields = (
        'full_name',
        'qualification',
        'user__username',
        'user__email',
        'department__name'
    )

    raw_id_fields = ('user', 'department')
    list_editable = ('is_available', 'is_active', 'consultation_fee')
    readonly_fields = ('department_link', 'secondary_departments_display', 'created_at', 'updated_at')
    filter_horizontal = ('secondary_departments',)

    def display_experience(self, obj):
        """Display formatted experience in admin list"""
        if obj.years_of_experience == 0:
            return "Fresh"
        elif obj.years_of_experience == 1:
            return "1 year"
        else:
            return f"{obj.years_of_experience} years"

    display_experience.short_description = 'Experience'
    display_experience.admin_order_field = 'years_of_experience'

    def department_link(self, obj):
        if obj.department:
            url = reverse('admin:core_department_change', args=[obj.department.id])
            return format_html('<a href="{}">{}</a>', url, obj.department.get_name_display())
        return "Not Assigned"

    department_link.short_description = 'Primary Department'

    def secondary_departments_display(self, obj):
        departments = obj.secondary_departments.all()
        if not departments:
            return "None"

        links = []
        for dept in departments:
            url = reverse('admin:core_department_change', args=[dept.id])
            links.append(f'<a href="{url}">{dept.get_name_display()}</a>')

        return format_html(', '.join(links))

    secondary_departments_display.short_description = 'Secondary Departments'

    # SIMPLIFIED FIELDSETS: Only use actual model fields
    fieldsets = (
        ('Basic Information', {
            'fields': ('user',)  # Removed full_name_display
        }),
        ('Department Information', {
            'fields': ('department', 'secondary_departments')
        }),
        ('Professional Information', {
            'fields': ('specialization', 'qualification', 'years_of_experience')
        }),
        ('Practice Details', {
            'fields': ('consultation_fee', 'is_available', 'is_active', 'rating')
        }),
        ('Schedule', {
            'fields': ('working_days', 'working_hours')
        }),
        ('Contact Information', {
            'fields': ('phone', 'address', 'hospital'),
            'classes': ('collapse',)
        }),
        ('Bio', {
            'fields': ('bio',)
        }),
        ('System Information', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

@admin.register(PatientProfile)
class PatientProfileAdmin(admin.ModelAdmin):
    list_display = (
        'full_name', 'patient_id', 'date_of_birth', 'gender', 'blood_group',
        'emergency_contact', 'age_display'
    )
    list_filter = ('gender', 'blood_group')
    search_fields = ('full_name', 'patient_id', 'contact_number', 'user__username', 'user__email')
    raw_id_fields = ('user',)
    readonly_fields = ('age_display', 'bmi_display', 'patient_id')

    def age_display(self, obj):
        if obj.date_of_birth:
            today = date.today()
            age = today.year - obj.date_of_birth.year
            if (today.month, today.day) < (obj.date_of_birth.month, obj.date_of_birth.day):
                age -= 1
            return f'{age} years'
        return 'Not specified'

    age_display.short_description = 'Age'

    def bmi_display(self, obj):
        if obj.height and obj.weight:
            try:
                height_in_m = float(obj.height) / 100
                bmi = float(obj.weight) / (height_in_m ** 2)
                return f'{bmi:.1f}'
            except (ValueError, TypeError):
                return 'Invalid data'
        return 'Not available'

    bmi_display.short_description = 'BMI'


@admin.register(Prescription)
class PrescriptionAdmin(admin.ModelAdmin):
    list_display = ('prescription_id', 'patient', 'doctor', 'prescribed_date',
                    'status', 'get_total_amount', 'pharmacy', 'get_medicine_count')
    list_filter = ('status', 'prescribed_date', 'doctor', 'pharmacy')
    search_fields = ('prescription_id', 'patient__full_name', 'doctor__full_name',
                     'diagnosis')
    readonly_fields = ('prescription_id', 'total_amount', 'created_at', 'updated_at', 'get_medicine_list')
    list_editable = ('status',)
    raw_id_fields = ('patient', 'doctor', 'pharmacy')

    # Add custom actions
    actions = ['mark_as_active', 'mark_as_dispensed', 'mark_as_cancelled', 'send_to_pharmacy',
               'create_bill_for_prescription']

    def get_medicine_count(self, obj):
        if obj.medicines:
            try:
                if isinstance(obj.medicines, str):
                    medicines_list = json.loads(obj.medicines)
                else:
                    medicines_list = obj.medicines
                return len(medicines_list) if isinstance(medicines_list, list) else 0
            except:
                return 0
        return 0

    get_medicine_count.short_description = 'Medicines'

    def get_medicine_list(self, obj):
        if obj.medicines:
            try:
                if isinstance(obj.medicines, str):
                    medicines_list = json.loads(obj.medicines)
                else:
                    medicines_list = obj.medicines

                if isinstance(medicines_list, list):
                    html = '<ul>'
                    for med in medicines_list:
                        medicine_name = med.get('medicine_name', med.get('name', 'Unknown'))
                        dosage = med.get('dosage', 'N/A')
                        frequency = med.get('frequency', 'N/A')
                        quantity = med.get('quantity', 1)
                        unit_price = med.get('unit_price', 0)
                        total_price = med.get('total_price', 0)
                        html += f'<li><strong>{medicine_name}</strong> - Dosage: {dosage}, Frequency: {frequency}, Qty: {quantity}, Price: ₹{unit_price}, Total: ₹{total_price}</li>'
                    html += '</ul>'
                    return format_html(html)
            except Exception as e:
                return f"Error parsing medicines: {str(e)}"
        return "No medicines"

    get_medicine_list.short_description = 'Medicine Details'

    def get_total_amount(self, obj):
        if obj.total_amount and obj.total_amount > 0:
            return f"₹{obj.total_amount:.2f}"
        return "₹0.00"

    get_total_amount.short_description = 'Amount'

    fieldsets = (
        ('Basic Information', {
            'fields': ('prescription_id', 'patient', 'doctor', 'pharmacy', 'status')
        }),
        ('Medical Information', {
            'fields': ('diagnosis', 'instructions', 'notes')
        }),
        ('Medicines', {
            'fields': ('medicines', 'get_medicine_list'),
            'classes': ('wide',)
        }),
        ('Dates', {
            'fields': ('prescribed_date', 'valid_until', 'next_followup')
        }),
        ('Pharmacy Details', {
            'fields': ('sent_to_pharmacy_at', 'pharmacy_notes',
                       'dispensed_by', 'dispensed_at'),
            'classes': ('collapse',)
        }),
        ('System Information', {
            'fields': ('total_amount', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
        ('Billing Information', {
            'fields': ('has_bill', 'get_bill_info'),
            'classes': ('collapse',)
        }),
    )

    def has_bill(self, obj):
        """Check if prescription has a bill"""
        return obj.billing is not None  # Changed from checking bills

    has_bill.boolean = True
    has_bill.short_description = 'Has Bill'

    def get_bill_info(self, obj):
        """Display bill information"""
        if obj.billing:  # Changed from checking bills
            return format_html(
                '<a href="{}">Bill #{}</a> - ₹{} - {}',
                reverse('admin:core_billing_change', args=[obj.billing.id]),
                obj.billing.billing_id,
                obj.billing.total_amount,
                obj.billing.get_status_display()
            )
        return "No bill created"

    get_bill_info.short_description = 'Bill Information'



    def formfield_for_dbfield(self, db_field, request, **kwargs):
        # Make medicines field a TextArea for easier editing with JSON format
        if db_field.name == 'medicines':
            kwargs['widget'] = forms.Textarea(attrs={'rows': 10, 'cols': 100})
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    # Custom actions for prescriptions
    @admin.action(description='Mark selected prescriptions as active')
    def mark_as_active(self, request, queryset):
        updated = queryset.update(status='active', updated_at=timezone.now())
        self.message_user(request, f'{updated} prescriptions marked as active.')

    @admin.action(description='Mark selected prescriptions as dispensed')
    def mark_as_dispensed(self, request, queryset):
        updated = queryset.update(
            status='dispensed',
            dispensed_at=timezone.now(),
            dispensed_by=request.user if hasattr(request.user, 'pharmacist_profile') else None,
            updated_at=timezone.now()
        )
        self.message_user(request, f'{updated} prescriptions marked as dispensed.')

    @admin.action(description='Mark selected prescriptions as cancelled')
    def mark_as_cancelled(self, request, queryset):
        updated = queryset.update(status='cancelled', updated_at=timezone.now())
        self.message_user(request, f'{updated} prescriptions marked as cancelled.')

    @admin.action(description='Send selected prescriptions to pharmacy')
    def send_to_pharmacy(self, request, queryset):
        updated = queryset.update(
            status='sent_to_pharmacy',
            sent_to_pharmacy_at=timezone.now(),
            updated_at=timezone.now()
        )
        self.message_user(request, f'{updated} prescriptions sent to pharmacy.')

    @admin.action(description='Create bill for selected prescriptions')
    def create_bill_for_prescription(self, request, queryset):
        """Manual action to create bills for prescriptions"""
        created_count = 0
        skipped_count = 0

        for prescription in queryset:
            # Check if bill already exists
            existing_bill = Billing.objects.filter(prescription=prescription, billing_type='prescription').first()

            if existing_bill:
                self.message_user(request,
                                  f'Prescription {prescription.prescription_id} already has bill #{existing_bill.billing_id}',
                                  level='warning')
                skipped_count += 1
                continue

            if prescription.total_amount and prescription.total_amount > 0:
                try:
                    billing = Billing.objects.create(
                        patient=prescription.patient,
                        prescription=prescription,
                        doctor=prescription.doctor,
                        billing_type='prescription',
                        amount=prescription.total_amount,
                        tax=0.00,
                        discount=0.00,
                        total_amount=prescription.total_amount,
                        description=f"Prescription #{prescription.prescription_id} - {len(prescription.medicines) if prescription.medicines else 0} medicines - {prescription.diagnosis[:50] if prescription.diagnosis else 'No diagnosis'}",
                        status='pending',
                        due_date=timezone.now().date() + timedelta(days=30),
                        items=[{
                            'name': medicine.get('name') or medicine.get('medicine_name') or 'Medicine',
                            'description': medicine.get('generic_name') or '',
                            'quantity': int(medicine.get('quantity', 1)),
                            'unit_price': float(medicine.get('unit_price', 0)),
                            'total': float(medicine.get('total_price', 0)),
                            'type': 'medicine'
                        } for medicine in prescription.medicines if
                            isinstance(medicine, dict)] if prescription.medicines else [],
                        notes=f'Prescribed by Dr. {prescription.doctor.full_name if prescription.doctor else "Unknown"} on {prescription.prescribed_date}. Diagnosis: {prescription.diagnosis[:100] if prescription.diagnosis else "Not specified"}'
                    )
                    created_count += 1
                    self.message_user(request,
                                      f'Created bill #{billing.billing_id} for prescription {prescription.prescription_id}',
                                      level='success')
                except Exception as e:
                    self.message_user(request,
                                      f'Error creating bill for prescription {prescription.prescription_id}: {str(e)}',
                                      level='error')
            else:
                self.message_user(request, f'Prescription {prescription.prescription_id} has no amount or medicines',
                                  level='warning')
                skipped_count += 1

        self.message_user(request, f'Created {created_count} bills, skipped {skipped_count} prescriptions')

    def save_model(self, request, obj, form, change):
        # First, save the prescription WITHOUT creating billing
        # The totals will be calculated in the model's save() method

        # Set dates if not set
        if not obj.prescribed_date:
            obj.prescribed_date = timezone.now().date()

        if not obj.valid_until and obj.prescribed_date:
            obj.valid_until = obj.prescribed_date + timedelta(days=30)

        # Save the prescription
        super().save_model(request, obj, form, change)

        # Now check if billing needs to be created
        # The signal will handle this, but we can also check here
        if not obj.billing and obj.total_amount > 0:
            print(f"Prescription {obj.prescription_id} saved without billing. Signal should create it.")

    def changelist_view(self, request, extra_context=None):
        # Add custom context for the changelist
        extra_context = extra_context or {}
        extra_context['total_prescriptions'] = Prescription.objects.count()
        extra_context['active_prescriptions'] = Prescription.objects.filter(status='active').count()
        extra_context['pending_prescriptions'] = Prescription.objects.filter(status='pending').count()
        extra_context['sent_prescriptions'] = Prescription.objects.filter(status='sent_to_pharmacy').count()

        # FIXED: Use the correct relationship name 'bills'
        prescriptions_with_bills = Prescription.objects.filter(
            prescription_bills__billing_type='prescription'
        ).distinct().count()

        extra_context['prescriptions_with_bills'] = prescriptions_with_bills
        extra_context['prescriptions_without_bills'] = Prescription.objects.count() - prescriptions_with_bills

        return super().changelist_view(request, extra_context=extra_context)


    @admin.action(description='Create missing bills for selected prescriptions')
    def create_missing_bills(self, request, queryset):
        """Manually create bills for prescriptions without bills"""
        created = 0
        skipped = 0

        for prescription in queryset:
            # Check if already has billing
            if prescription.billing:
                skipped += 1
                continue

            try:
                if prescription.total_amount > 0:
                    # Create billing using the signal logic
                    from core import signals
                    signals.create_prescription_billing_signal(
                        sender=Prescription,
                        instance=prescription,
                        created=False,
                        **{}
                    )
                    created += 1
                    self.message_user(request, f"Created bill for prescription {prescription.prescription_id}",
                                      level='success')
                else:
                    self.message_user(request, f"Prescription {prescription.prescription_id} has zero amount",
                                      level='warning')
                    skipped += 1
            except Exception as e:
                self.message_user(request, f"Error creating bill for {prescription.prescription_id}: {e}", level='error')

        self.message_user(request, f"Created {created} bills, skipped {skipped} prescriptions")


    # Add this action to the actions list
    actions = ['mark_as_active', 'mark_as_dispensed', 'mark_as_cancelled', 'send_to_pharmacy',
               'create_missing_bills']  # Changed from create_bill_for_prescription

# ==================== DASHBOARD VIEWS ====================

class DashboardAPIView(APIView):
    authentication_classes = [JWTAuthentication] if 'JWTAuthentication' in locals() else []
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.is_staff and not request.user.is_superuser:
            return Response({"error": "Unauthorized"}, status=status.HTTP_403_FORBIDDEN)

        # Calculate stats
        total_users = User.objects.count()
        total_patients = PatientProfile.objects.count()
        total_doctors = DoctorProfile.objects.count()
        total_pharmacists = PharmacistProfile.objects.count()
        total_appointments = Appointment.objects.count()

        # Calculate today's appointments
        today = timezone.now().date()
        today_appointments = Appointment.objects.filter(appointment_date=today).count()

        # Calculate revenue (from billing and appointments)
        total_revenue = Billing.objects.filter(status='paid').aggregate(
            total=Sum('total_amount')
        )['total'] or 0

        # Add consultation fees from appointments
        consultation_revenue = Appointment.objects.filter(
            status='completed'
        ).aggregate(
            total=Sum('doctor__consultation_fee')
        )['total'] or 0

        total_revenue += consultation_revenue

        stats = {
            'total_users': total_users,
            'total_patients': total_patients,
            'total_doctors': total_doctors,
            'total_pharmacists': total_pharmacists,
            'total_pharmacies': Pharmacy.objects.filter(is_active=True).count(),
            'total_appointments': total_appointments,
            'today_appointments': today_appointments,
            'total_revenue': total_revenue,
            'pending_appointments': Appointment.objects.filter(status='pending').count(),
            'completed_appointments': Appointment.objects.filter(status='completed').count(),
            'total_prescriptions': Prescription.objects.count(),
            'pending_prescriptions': Prescription.objects.filter(status='pending').count(),
            'active_medicines': Medicine.objects.filter(is_available=True).count(),
            'low_stock_medicines': Medicine.objects.filter(quantity__lt=10).count(),
        }

        return Response({
            'stats': stats,
            'success': True
        })


# Hospital Facility, Resource, and Staff admins

@admin.register(HospitalFacility)
class HospitalFacilityAdmin(admin.ModelAdmin):
    list_display = (
        'name', 'facility_type', 'location', 'floor', 'room_number',
        'status', 'capacity', 'current_occupancy', 'is_active'
    )
    list_filter = ('facility_type', 'status', 'department', 'is_active')
    search_fields = ('name', 'location', 'room_number', 'description')
    list_editable = ('status', 'is_active')
    readonly_fields = ('created_at', 'updated_at')

    fieldsets = (
        ('Basic Information', {
            'fields': ('name', 'facility_type', 'department', 'location')
        }),
        ('Room Details', {
            'fields': ('floor', 'room_number', 'capacity', 'current_occupancy', 'status')
        }),
        ('Description & Equipment', {
            'fields': ('description', 'equipment'),
            'classes': ('collapse',)
        }),
        ('Status', {
            'fields': ('is_active',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = (
        'name', 'resource_type', 'category', 'serial_number', 'location',
        'status', 'current_value', 'is_active'
    )
    list_filter = ('resource_type', 'status', 'location', 'is_active')
    search_fields = ('name', 'serial_number', 'model', 'manufacturer', 'category')
    list_editable = ('status', 'is_active')
    readonly_fields = ('created_at', 'updated_at')
    raw_id_fields = ('location',)

    fieldsets = (
        ('Basic Information', {
            'fields': ('name', 'resource_type', 'category', 'serial_number')
        }),
        ('Manufacturer Details', {
            'fields': ('model', 'manufacturer')
        }),
        ('Financial Information', {
            'fields': ('purchase_date', 'purchase_cost', 'current_value')
        }),
        ('Location & Status', {
            'fields': ('location', 'status', 'is_active')
        }),
        ('Maintenance', {
            'fields': ('maintenance_schedule', 'last_maintenance', 'next_maintenance'),
            'classes': ('collapse',)
        }),
        ('Notes', {
            'fields': ('notes',),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )


@admin.register(Staff)
class StaffAdmin(admin.ModelAdmin):
    list_display = (
        'user',
        'staff_id',
        'staff_type',
        'department_link',
        'experience',
        'date_of_joining',
        'is_active'
    )

    list_filter = ('staff_type', 'department', 'is_active')


    def department_link(self, obj):
        if obj.department:
            url = reverse('admin:core_department_change', args=[obj.department.id])
            return format_html('<a href="{}">{}</a>', url, obj.department.get_name_display())
        return "Not Assigned"

    department_link.short_description = 'Department'

class RecentActivityAPIView(APIView):
    authentication_classes = [JWTAuthentication] if 'JWTAuthentication' in locals() else []
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.is_staff:
            return Response({"error": "Unauthorized"}, status=status.HTTP_403_FORBIDDEN)

        # Get recent users
        recent_users = User.objects.order_by('-date_joined')[:5].values(
            'id', 'username', 'email', 'date_joined'
        )

        # Get recent appointments
        recent_appointments = Appointment.objects.select_related(
            'patient', 'doctor'
        ).order_by('-created_at')[:5].values(
            'appointment_id',
            'patient__full_name',
            'doctor__full_name',
            'appointment_date',
            'status',
            'created_at'
        )

        # Get recent prescriptions
        recent_prescriptions = Prescription.objects.select_related(
            'patient', 'doctor', 'pharmacy'
        ).order_by('-created_at')[:5].values(
            'prescription_id',
            'patient__full_name',
            'doctor__full_name',
            'pharmacy__name',
            'status',
            'total_amount',
            'created_at'
        )

        return Response({
            'recent_users': list(recent_users),
            'recent_appointments': list(recent_appointments),
            'recent_prescriptions': list(recent_prescriptions),
            'success': True
        })


# ==================== URL CONFIGURATION ====================

def get_admin_urls():
    from django.urls import path
    return [
        path('api/admin/dashboard/stats/', DashboardAPIView.as_view(), name='admin_dashboard_stats'),
        path('api/admin/dashboard/recent-activity/', RecentActivityAPIView.as_view(), name='admin_recent_activity'),
    ]


urlpatterns = get_admin_urls()



