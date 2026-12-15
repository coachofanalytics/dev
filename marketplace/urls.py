from django.urls import path

from . import views

app_name = "marketplace"

urlpatterns = [
    # Browse views
    path("businesses/", views.browse_businesses, name="browse_businesses"),
    path("opportunities/", views.browse_opportunities, name="browse_opportunities"),
    path("jobs/", views.browse_jobs, name="browse_jobs"),
    # Business actions - must come before detail views to avoid slug matching
    path("business/update/", views.update_business_profile, name="update_business_profile"),
    path(
        "opportunity/post/", views.post_investment_opportunity, name="post_investment_opportunity"
    ),
    path("opportunity/upload/", views.upload_opportunities, name="upload_opportunities"),
    path("job/post/", views.post_job_opportunity, name="post_job_opportunity"),
    path("investors/", views.find_investors, name="find_investors"),
    # User's own listings (authorization-protected)
    path("my/opportunities/", views.my_opportunities, name="my_opportunities"),
    path("my/jobs/", views.my_jobs, name="my_jobs"),
    path("my/applications/", views.my_applications, name="my_applications"),
    # Edit/Delete views (authorization-protected - owner only)
    path(
        "opportunity/<slug:slug>/edit/", views.edit_investment_opportunity, name="edit_opportunity"
    ),
    path(
        "opportunity/<slug:slug>/delete/",
        views.delete_investment_opportunity,
        name="delete_opportunity",
    ),
    path("job/<slug:slug>/edit/", views.edit_job_opportunity, name="edit_job"),
    path("job/<slug:slug>/delete/", views.delete_job_opportunity, name="delete_job"),
    # Job applications management (authorization-protected)
    path("job/<slug:slug>/applications/", views.job_applications, name="job_applications"),
    path(
        "application/<int:application_id>/status/",
        views.update_application_status,
        name="update_application_status",
    ),
    # Detail views - slug patterns come after specific paths
    path("business/<int:business_id>/", views.business_detail, name="business_detail"),
    path("opportunity/<slug:slug>/", views.opportunity_detail, name="opportunity_detail"),
    path("opportunity/<slug:slug>/invest/", views.initiate_investment, name="initiate_investment"),
    path("job/<slug:slug>/", views.job_detail, name="job_detail"),
    # Saved items
    path("opportunity/<slug:slug>/toggle/", views.toggle_opportunity, name="toggle_opportunity"),
    path("job/<slug:slug>/toggle/", views.toggle_job, name="toggle_job"),
    path("job/<slug:slug>/apply/", views.apply_job, name="apply_job"),
    path("proposals/", views.investment_proposals, name="investment_proposals"),
    path("proposals/<int:investment_id>/answer/", views.answer_proposal, name="answer_proposal"),
    path("saved/", views.my_saved_items, name="my_saved_items"),
    path("save/", views.save_item, name="save_item"),
    # Staff-only URLs
    path("staff/manual-match/create/", views.manual_match_create, name="manual_match_create"),
    path("staff/manual-match/", views.manual_match_list, name="manual_match_list"),
    # Investor matches
    path("matches/", views.investor_matches, name="investor_matches"),
]
