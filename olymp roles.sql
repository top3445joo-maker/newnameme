-- выполняется под postgres; можно запускать повторно
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'olymp_admin') THEN
    CREATE ROLE olymp_admin LOGIN PASSWORD 'admin_pass' CREATEROLE;
  ELSE
    ALTER ROLE olymp_admin LOGIN PASSWORD 'admin_pass' CREATEROLE;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'olymp_manager') THEN
    CREATE ROLE olymp_manager LOGIN PASSWORD 'manager_pass';
  ELSE
    ALTER ROLE olymp_manager LOGIN PASSWORD 'manager_pass';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'olymp_user') THEN
    CREATE ROLE olymp_user LOGIN PASSWORD 'user_pass';
  ELSE
    ALTER ROLE olymp_user LOGIN PASSWORD 'user_pass';
  END IF;
END $$;

DROP DATABASE IF EXISTS olymp WITH (FORCE);
CREATE DATABASE olymp OWNER olymp_admin ENCODING 'UTF8' TEMPLATE template0;
