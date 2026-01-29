# backend/core/permissions.py
from rest_framework.permissions import BasePermission

class IsDoctor(BasePermission):
    """
    Check if user is a doctor
    """
    def has_permission(self, request, view):
        # Check if user is authenticated and has doctor profile
        if request.user and request.user.is_authenticated:
            return hasattr(request.user, 'doctor_profile')
        return False


class IsPatient(BasePermission):
    """
    Check if user is a patient
    """
    def has_permission(self, request, view):
        # Check if user is authenticated and has patient profile
        if request.user and request.user.is_authenticated:
            return hasattr(request.user, 'patient_profile')
        return False


class IsPharmacist(BasePermission):
    """
    Check if user is a pharmacist
    """
    def has_permission(self, request, view):
        # Check if user is authenticated and has pharmacist profile
        if request.user and request.user.is_authenticated:
            return hasattr(request.user, 'pharmacist_profile')
        return False


class IsAdmin(BasePermission):
    """
    Check if user is an admin/staff
    """
    def has_permission(self, request, view):
        return request.user and request.user.is_authenticated and request.user.is_staff


class IsDoctorOrAdmin(BasePermission):
    """Check if user is either a doctor or admin"""

    def has_permission(self, request, view):
        is_doctor = bool(request.user and
                         (request.user.groups.filter(name='Doctor').exists() or
                          hasattr(request.user, 'doctor_profile')))

        is_admin = bool(request.user and
                        (request.user.is_superuser or
                         request.user.groups.filter(name='Admin').exists() or
                         request.user.is_staff))

        return is_doctor or is_admin

    def has_object_permission(self, request, view, obj):
        # For doctors, they can only edit their own prescriptions
        if hasattr(request.user, 'doctor_profile'):
            return obj.doctor.user == request.user
        # Admins can edit any prescription
        return bool(request.user and
                    (request.user.is_superuser or
                     request.user.groups.filter(name='Admin').exists()))