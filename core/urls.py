from django.urls import path
from . import views
from .views import simple_login_test

urlpatterns = [
    # ==================== AUTHENTICATION ====================
    path('auth/register/', views.AuthViewSet.as_view({'post': 'register'}), name='auth-register'),
    path('auth/login/', views.AuthViewSet.as_view({'post': 'login'}), name='auth-login'),

    # ==================== DASHBOARD STATISTICS ====================
    path('admin/dashboard/stats/', views.admin_dashboard_stats, name='admin-dashboard-stats'),
    path('patient/dashboard/stats/', views.patient_dashboard_stats, name='patient-dashboard-stats'),
    path('doctor/dashboard/stats/', views.doctor_dashboard_stats, name='doctor-dashboard-stats'),
    path('user-data/', views.get_user_data, name='user-data'),

    # ==================== DOCTOR ENDPOINTS ====================
    path('doctor/profile/', views.DoctorProfileView.as_view(), name='doctor-profile'),
    path('doctor/appointments/', views.DoctorAppointmentsView.as_view(), name='doctor-appointments'),
    path('doctor/patients/', views.DoctorPatientsView.as_view(), name='doctor-patients'),
    path('doctor/patient/<int:patient_id>/', views.DoctorPatientDetailView.as_view(), name='doctor-patient-detail'),
    path('doctor/prescriptions/', views.DoctorPrescriptionsView.as_view(), name='doctor-prescriptions'),
    path('doctor/create-prescription/', views.DoctorCreatePrescriptionView.as_view(),
         name='doctor-create-prescription'),

    # ==================== DOCTOR APPOINTMENT ACTIONS ====================
    path('appointments/<int:appointment_id>/complete/', views.CompleteAppointmentView.as_view(),
         name='complete-appointment'),
    path('appointments/<int:appointment_id>/cancel/', views.CancelAppointmentView.as_view(), name='cancel-appointment'),
    path('appointments/<int:appointment_id>/reschedule/', views.RescheduleAppointmentView.as_view(),
         name='reschedule-appointment'),

    # ==================== PATIENT ENDPOINTS ====================
    path('patient/profile/', views.PatientProfileView.as_view(), name='patient-profile'),
    path('patient/appointments/', views.PatientAppointmentsView.as_view(), name='patient-appointments'),
    path('patient/prescriptions/', views.PatientPrescriptionsView.as_view(), name='patient-prescriptions'),

    # ==================== APPOINTMENT ENDPOINTS ====================
    path('available-doctors/', views.AvailableDoctorsView.as_view(), name='available-doctors'),
    path('available-doctors-detailed/', views.AvailableDoctorsDetailedView.as_view(),
         name='available-doctors-detailed'),
    # REMOVED DUPLICATE: Keep only one available-time-slots endpoint
    path('available-time-slots/<int:doctor_id>/<str:date>/', views.AvailableTimeSlotsView.as_view(),
         name='available-time-slots'),
    path('appointments/create/', views.CreateAppointmentView.as_view(), name='create-appointment'),
    # REMOVED DUPLICATE: Cancel appointment is already defined above

    # ==================== APPOINTMENT BOOKING ENDPOINTS ====================
    path('specializations/', views.SpecializationsView.as_view(), name='specializations-list'),
    path('doctors-by-specialization/<str:specialization>/', views.DoctorsBySpecializationView.as_view(),
         name='doctors-by-specialization'),

    path('debug/doctors/', views.DebugDoctorsView.as_view(), name='debug-doctors'),
    path('debug/specializations/', views.SpecializationsView.as_view(), name='debug-specializations'),

    # ==================== PHARMACY & PHARMACIST ENDPOINTS ====================
    path('pharmacist/prescriptions/', views.PharmacistPrescriptionsView.as_view(), name='pharmacist-prescriptions'),
    path('pharmacist/dashboard/', views.PharmacistDashboardView.as_view(), name='pharmacist-dashboard'),
    path('pharmacist/prescriptions/<int:prescription_id>/update-status/', views.UpdatePrescriptionStatusView.as_view(),
         name='update-prescription-status'),
    path('pharmacist/prescriptions/<int:prescription_id>/send-to-pharmacy/', views.SendToPharmacyView.as_view(),
         name='send-to-pharmacy'),

    path('pharmacy/medicines/', views.PharmacyMedicinesView.as_view(), name='pharmacy-medicines'),
    path('pharmacy/medicines/create/', views.CreateMedicineView.as_view(), name='create-medicine'),
    path('pharmacy/medicines/<int:medicine_id>/update/', views.UpdateMedicineView.as_view(), name='update-medicine'),
    path('debug/medicines-count/', views.debug_medicines_count, name='debug-medicines-count'),
    path('medicines/', views.MedicineListView.as_view(), name='medicines-list'),

    # ==================== BILLING & PAYMENT ENDPOINTS ====================
    path('patient/bills/', views.PatientBillsView.as_view(), name='patient-bills'),
    path('api/billing/<str:billing_id>/create-payment-intent/',
         views.CreateBillingPaymentIntentView.as_view(),
         name='create-payment-intent'),
    path('api/billing/<str:billing_id>/confirm-payment/',
         views.ConfirmBillingPaymentView.as_view(),
         name='confirm-payment'),
    # ADD THIS MISSING ENDPOINT:
    path('api/billing/<str:billing_id>/payment-status/',
         views.BillingPaymentStatusView.as_view(),
         name='payment-status'),
    path('stripe/webhook/', views.StripeBillingWebhookView.as_view(), name='stripe-webhook'),

    # ==================== ADMIN ENDPOINTS ====================
    path('admin/users/', views.AdminUsersView.as_view(), name='admin-users'),
    path('admin/doctors/', views.AdminDoctorsView.as_view(), name='admin-doctors'),
    path('admin/patients/', views.AdminPatientsView.as_view(), name='admin-patients'),
    path('admin/appointments/', views.AdminAppointmentsView.as_view(), name='admin-appointments'),
    path('admin/prescriptions/', views.AdminPrescriptionsView.as_view(), name='admin-prescriptions'),
    path('admin/bills/', views.AdminBillsView.as_view(), name='admin-bills'),

    # ==================== VIEWSETS ====================
    path('doctors/', views.DoctorProfileViewSet.as_view({'get': 'list', 'post': 'create'}), name='doctors-list'),
    path('doctors/<int:pk>/',
         views.DoctorProfileViewSet.as_view({'get': 'retrieve', 'put': 'update', 'delete': 'destroy'}),
         name='doctors-detail'),
    path('patients/', views.PatientProfileViewSet.as_view({'get': 'list', 'post': 'create'}), name='patients-list'),
    path('patients/<int:pk>/',
         views.PatientProfileViewSet.as_view({'get': 'retrieve', 'put': 'update', 'delete': 'destroy'}),
         name='patients-detail'),
    path('appointments/', views.AppointmentViewSet.as_view({'get': 'list', 'post': 'create'}),
         name='appointments-list'),
    path('appointments/<int:pk>/',
         views.AppointmentViewSet.as_view({'get': 'retrieve', 'put': 'update', 'delete': 'destroy'}),
         name='appointments-detail'),
    path('medical-records/', views.MedicalRecordViewSet.as_view({'get': 'list', 'post': 'create'}),
         name='medical-records-list'),
    path('medical-records/<int:pk>/',
         views.MedicalRecordViewSet.as_view({'get': 'retrieve', 'put': 'update', 'delete': 'destroy'}),
         name='medical-records-detail'),
    path('prescriptions/', views.PrescriptionViewSet.as_view({'get': 'list', 'post': 'create'}),
         name='prescriptions-list'),
    path('prescriptions/<int:pk>/',
         views.PrescriptionViewSet.as_view({'get': 'retrieve', 'put': 'update', 'delete': 'destroy'}),
         name='prescriptions-detail'),

    path('prescriptions/<int:pk>/update/', views.PrescriptionUpdateAPIView.as_view(), name='prescription-update'),
    path('prescriptions/<int:prescription_id>/doctor-update/', views.DoctorUpdatePrescriptionView.as_view(),
         name='doctor-prescription-update'),

    # ==================== DEBUG ENDPOINTS ====================
    path('debug/user-info/', views.DebugUserInfoView.as_view(), name='debug-user-info'),
    path('debug/bills-check/', views.DebugBillsCheckView.as_view(), name='debug-bills-check'),
    path('test/appointment-create/', views.test_appointment_create, name='test-appointment-create'),

    # ==================== MEDICAL RECORDS ENDPOINTS ====================
    path('doctor/patient/<int:patient_id>/medical-records/', views.DoctorPatientMedicalRecordsView.as_view(),
         name='doctor-patient-medical-records'),

    # ==================== PRESCRIPTION ACTIONS ====================
    path('prescriptions/<int:prescription_id>/send-to-pharmacy/', views.SendPrescriptionToPharmacyView.as_view(),
         name='send-prescription-to-pharmacy'),
    path('prescriptions/<int:prescription_id>/print/', views.PrintPrescriptionView.as_view(),
         name='print-prescription'),

    # ==================== NEW ENDPOINTS FOR FRONTEND ====================
    path('api/medicines/', views.MedicineListView.as_view(), name='api-medicines'),
    path('api/prescriptions/<int:pk>/', views.PrescriptionViewSet.as_view({'get': 'retrieve'}),
         name='api-prescription-detail'),

    # ==================== ADD THESE MISSING ENDPOINTS ====================

    path('patient/bills/sync/', views.force_sync_patient_bills, name='force-sync-bills'),
    path('bills/sync/', views.SyncBillsView.as_view(), name='sync-bills'),
    path('admin/bills/<int:bill_id>/', views.AdminBillDetailView.as_view(), name='admin-bill-detail'),

    # Medicine management endpoints
    path('admin/medicines/', views.AdminMedicinesView.as_view(), name='admin-medicines'),
    path('admin/medicines/create/', views.AdminCreateMedicineView.as_view(), name='admin-create-medicine'),
    path('admin/medicines/<int:medicine_id>/update/', views.AdminUpdateMedicineView.as_view(),
         name='admin-update-medicine'),
    path('admin/medicines/<int:medicine_id>/delete/', views.AdminDeleteMedicineView.as_view(),
         name='admin-delete-medicine'),

    # Hospital facilities and resources
    path('admin/facilities/', views.AdminHospitalFacilitiesView.as_view(), name='admin-facilities'),
    path('admin/resources/', views.AdminResourcesView.as_view(), name='admin-resources'),
    path('admin/resources/create/', views.AdminResourcesView.as_view(), name='admin-create-resource'),
    path('admin/resources/<int:resource_id>/', views.AdminResourceDetailView.as_view(), name='admin-resource-detail'),
    path('admin/stats/all/', views.AdminStatsView.as_view(), name='admin-all-stats'),



    path('api/patient/bills/', views.PatientBillsView.as_view(), name='patient_bills'),
    path('api/debug-bills-creation/', views.debug_bills_creation, name='debug_bills'),
    path('api/force-sync-bills/', views.force_sync_patient_bills, name='force_sync_bills'),

    path('generate-missing-prescription-bills/', views.generate_missing_prescription_bills,
     name='generate-missing-prescription-bills'),
    # Add this line in urls.py with other dashboard endpoints:
    path('admin/dashboard/recent-activity/', views.admin_dashboard_recent_activity, name='admin-dashboard-recent-activity'),

# In urls.py, add:
    path('admin/create-missing-bills/', views.create_missing_bills_for_all, name='create-missing-bills'),




    # In urls.py - Add these endpoints:

    # Users CRUD
    path('admin/users/<int:pk>/', views.AdminUserDetailView.as_view(), name='admin-user-detail'),

    # Doctors CRUD
    path('admin/doctors/<int:pk>/', views.AdminDoctorDetailView.as_view(), name='admin-doctor-detail'),

    # Patients CRUD
    path('admin/patients/<int:pk>/', views.AdminPatientDetailView.as_view(), name='admin-patient-detail'),

    # Appointments CRUD
    path('admin/appointments/<int:pk>/', views.AdminAppointmentDetailView.as_view(), name='admin-appointment-detail'),

    # Prescriptions CRUD
    path('admin/prescriptions/<int:pk>/', views.AdminPrescriptionDetailView.as_view(), name='admin-prescription-detail'),

    # Departments CRUD
    path('departments/', views.DepartmentViewSet.as_view({'get': 'list', 'post': 'create'}), name='departments'),
    path('departments/<int:pk>/', views.DepartmentViewSet.as_view({'get': 'retrieve', 'put': 'update', 'delete': 'destroy'}), name='department-detail'),


    path('admin/bills/<int:pk>/', views.AdminBillDetailView.as_view(), name='admin-bill-detail'),

    path('admin/users/create/', views.AdminCreateUserView.as_view(), name='admin_create_user'),
    path('pharmacies/', views.PharmacyListView.as_view(), name='pharmacy_list'),

    path('admin/pharmacies/', views.AdminPharmaciesView.as_view(), name='admin-pharmacies'),

    path('api/prescriptions/<int:prescription_id>/update-bill/', views.update_prescription_bill, name='update-prescription-bill'),

    # Add these URLs to your core/urls.py
    path('admin/facilities/', views.get_all_hospital_facilities, name='admin_facilities'),
    path('admin/facilities/create/', views.create_hospital_facility, name='create_hospital_facility'),
    path('admin/facilities/<int:id>/update/', views.update_hospital_facility, name='update_hospital_facility'),
    path('admin/facilities/<int:id>/delete/', views.delete_hospital_facility, name='delete_hospital_facility'),

    path('api/health-education/categories/', views.HealthEducationViewSet.as_view({'get': 'categories'}),
         name='health-education-categories'),
    path('api/health-education/featured/', views.HealthEducationViewSet.as_view({'get': 'featured'}),
         name='health-education-featured'),
    path('api/health-education/category/<str:category>/', views.HealthEducationViewSet.as_view({'get': 'by_category'}),
         name='health-education-by-category'),

    # Staff endpoints
    path('admin/staff/', views.AdminStaffView.as_view(), name='admin-staff'),
    path('admin/staff/<int:pk>/', views.AdminStaffDetailView.as_view(), name='admin-staff-detail'),

    # Pharmacist endpoints
    path('admin/pharmacists/', views.AdminPharmacistView.as_view(), name='admin-pharmacists'),
    path('admin/pharmacists/<int:pk>/', views.AdminPharmacistDetailView.as_view(), name='admin-pharmacist-detail'),

    # Pharmacy endpoints
    path('admin/pharmacies/', views.AdminPharmaciesView.as_view(), name='admin-pharmacies'),
    path('admin/pharmacies/<int:pk>/', views.AdminPharmacyDetailView.as_view(), name='admin-pharmacy-detail'),


    path('doctor/medicines/', views.DoctorMedicinesView.as_view(), name='doctor-medicines'),

    path('debug/prescriptions/', views.CheckPrescriptionStatusView.as_view(), name='debug_prescriptions'),



    path('api/simple-login-test/', simple_login_test, name='simple-login-test'),

    path('', views.api_home, name='home'),
]