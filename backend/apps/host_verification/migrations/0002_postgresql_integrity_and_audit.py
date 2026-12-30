from django.db import migrations

FORWARD_SQL = """
ALTER TABLE business_verifications
    ADD CONSTRAINT hv_biz_case_subject_fk
    FOREIGN KEY (case_id, business_subject_key)
    REFERENCES host_verification_cases (id, business_subject_key)
    ON DELETE NO ACTION;

ALTER TABLE listing_authorization_checks
    ADD CONSTRAINT hv_auth_case_host_fk
    FOREIGN KEY (case_id, host_id)
    REFERENCES host_verification_cases (id, host_id)
    ON DELETE NO ACTION;

ALTER TABLE listing_authorization_checks
    ADD CONSTRAINT hv_auth_listing_host_fk
    FOREIGN KEY (listing_id, host_id)
    REFERENCES listings (id, host_id)
    ON DELETE NO ACTION;

ALTER TABLE verification_status_history
    ADD CONSTRAINT hv_hist_identity_case_fk
    FOREIGN KEY (case_id, identity_check_id)
    REFERENCES identity_verification_checks (case_id, id)
    ON DELETE NO ACTION;

ALTER TABLE verification_status_history
    ADD CONSTRAINT hv_hist_business_case_fk
    FOREIGN KEY (case_id, business_verification_id)
    REFERENCES business_verifications (case_id, id)
    ON DELETE NO ACTION;

ALTER TABLE verification_status_history
    ADD CONSTRAINT hv_hist_authority_case_fk
    FOREIGN KEY (case_id, listing_authorization_check_id)
    REFERENCES listing_authorization_checks (case_id, id)
    ON DELETE NO ACTION;

ALTER TABLE verification_status_history
    ADD CONSTRAINT hv_hist_document_case_fk
    FOREIGN KEY (case_id, document_id)
    REFERENCES verification_documents (case_id, id)
    ON DELETE NO ACTION;

ALTER TABLE verification_status_history
    ADD CONSTRAINT hv_hist_actor_user_fk
    FOREIGN KEY (actor_id)
    REFERENCES users (id)
    ON DELETE SET NULL;

CREATE FUNCTION host_verification_protect_status_history()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'UPDATE'
       AND pg_trigger_depth() > 1
       AND OLD.actor_id IS NOT NULL
       AND NEW.actor_id IS NULL
       AND NOT EXISTS (
           SELECT 1 FROM users WHERE id = OLD.actor_id
       )
       AND (to_jsonb(NEW) - 'actor_id') = (to_jsonb(OLD) - 'actor_id') THEN
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'Host verification status history is immutable'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER hv_status_history_immutable
BEFORE UPDATE OR DELETE ON verification_status_history
FOR EACH ROW
EXECUTE FUNCTION host_verification_protect_status_history();
"""

REVERSE_SQL = """
DROP TRIGGER hv_status_history_immutable ON verification_status_history;
DROP FUNCTION host_verification_protect_status_history();

ALTER TABLE verification_status_history
    DROP CONSTRAINT hv_hist_identity_case_fk;
ALTER TABLE verification_status_history
    DROP CONSTRAINT hv_hist_business_case_fk;
ALTER TABLE verification_status_history
    DROP CONSTRAINT hv_hist_authority_case_fk;
ALTER TABLE verification_status_history
    DROP CONSTRAINT hv_hist_document_case_fk;
ALTER TABLE verification_status_history
    DROP CONSTRAINT hv_hist_actor_user_fk;
ALTER TABLE listing_authorization_checks
    DROP CONSTRAINT hv_auth_case_host_fk;
ALTER TABLE listing_authorization_checks
    DROP CONSTRAINT hv_auth_listing_host_fk;
ALTER TABLE business_verifications
    DROP CONSTRAINT hv_biz_case_subject_fk;

"""


class Migration(migrations.Migration):
    dependencies = [
        ("host_verification", "0001_initial"),
        ("listings", "0009_listing_listings_id_host_uq"),
    ]

    operations = [
        migrations.RunSQL(
            sql=FORWARD_SQL,
            reverse_sql=REVERSE_SQL,
        ),
    ]
