-- As if Ana and Bruno had already accepted the editor on LS Login's consent page, and
-- chosen to be asked no more. So a silent request (prompt=none) from the editor, with
-- their session open, comes back with a code, as it does on the real LS Login once a
-- person makes that choice. For the client id of env/local.env.example. Runs after
-- schema.sql.
INSERT INTO approved_site (user_id, client_id, creation_date, access_date)
VALUES ('ana@example.org', 'biochef-editor', NOW(), NOW());
INSERT INTO approved_site_scope (owner_id, scope)
SELECT LAST_INSERT_ID(), s FROM (SELECT 'openid' s UNION SELECT 'profile' UNION SELECT 'email'
  UNION SELECT 'ga4gh_passport_v1' UNION SELECT 'offline_access') scopes;
INSERT INTO approved_site (user_id, client_id, creation_date, access_date)
VALUES ('bruno@example.org', 'biochef-editor', NOW(), NOW());
INSERT INTO approved_site_scope (owner_id, scope)
SELECT LAST_INSERT_ID(), s FROM (SELECT 'openid' s UNION SELECT 'profile' UNION SELECT 'email'
  UNION SELECT 'ga4gh_passport_v1' UNION SELECT 'offline_access') scopes;
