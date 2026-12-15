# Generated manually for database indexes

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('marketplace', '0001_initial'),
    ]

    operations = [
        # BusinessProfile indexes
        migrations.AddIndex(
            model_name='businessprofile',
            index=models.Index(fields=['industry'], name='marketplace_industr_7a8c1e_idx'),
        ),
        migrations.AddIndex(
            model_name='businessprofile',
            index=models.Index(fields=['funding_stage'], name='marketplace_funding_a1b2c3_idx'),
        ),
        migrations.AddIndex(
            model_name='businessprofile',
            index=models.Index(fields=['created_at'], name='marketplace_bp_create_idx'),
        ),
        # InvestmentOpportunity indexes
        migrations.AddIndex(
            model_name='investmentopportunity',
            index=models.Index(fields=['business'], name='marketplace_io_biz_idx'),
        ),
        migrations.AddIndex(
            model_name='investmentopportunity',
            index=models.Index(fields=['status'], name='marketplace_io_status_idx'),
        ),
        migrations.AddIndex(
            model_name='investmentopportunity',
            index=models.Index(fields=['industry'], name='marketplace_io_ind_idx'),
        ),
        migrations.AddIndex(
            model_name='investmentopportunity',
            index=models.Index(fields=['created_at'], name='marketplace_io_create_idx'),
        ),
        migrations.AddIndex(
            model_name='investmentopportunity',
            index=models.Index(fields=['status', 'created_at'], name='marketplace_io_stat_cr_idx'),
        ),
        # JobOpportunity indexes
        migrations.AddIndex(
            model_name='jobopportunity',
            index=models.Index(fields=['business'], name='marketplace_jo_biz_idx'),
        ),
        migrations.AddIndex(
            model_name='jobopportunity',
            index=models.Index(fields=['status'], name='marketplace_jo_status_idx'),
        ),
        migrations.AddIndex(
            model_name='jobopportunity',
            index=models.Index(fields=['job_type'], name='marketplace_jo_type_idx'),
        ),
        migrations.AddIndex(
            model_name='jobopportunity',
            index=models.Index(fields=['created_at'], name='marketplace_jo_create_idx'),
        ),
        migrations.AddIndex(
            model_name='jobopportunity',
            index=models.Index(fields=['status', 'created_at'], name='marketplace_jo_stat_cr_idx'),
        ),
        # JobApplication indexes
        migrations.AddIndex(
            model_name='jobapplication',
            index=models.Index(fields=['job'], name='marketplace_ja_job_idx'),
        ),
        migrations.AddIndex(
            model_name='jobapplication',
            index=models.Index(fields=['applicant'], name='marketplace_ja_appl_idx'),
        ),
        migrations.AddIndex(
            model_name='jobapplication',
            index=models.Index(fields=['status'], name='marketplace_ja_status_idx'),
        ),
        migrations.AddIndex(
            model_name='jobapplication',
            index=models.Index(fields=['applied_at'], name='marketplace_ja_applied_idx'),
        ),
    ]
