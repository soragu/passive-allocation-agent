-- =====================================================================
-- passive-allocation-agent · 一次性建库脚本
-- 目标实例：本机 Oracle AI Database 26ai Free
--   Host : 127.0.0.1
--   Port : 1521
--   PDB  : FREEPDB1
-- 执行身份：SYSDBA 或 SYSTEM（需要 CREATE USER 权限）
-- 幂等性  ：用户已存在则跳过创建，授权可重复执行
-- =====================================================================

-- 若当前连接的不是 FREEPDB1，先切换容器（以 SYSDBA 连接 CDB$ROOT 时必需）：
-- ALTER SESSION SET CONTAINER = FREEPDB1;

-- ---------------------------------------------------------------------
-- 1) 创建应用用户（独立 schema，与 RECRUITMENT / VECTOR 完全隔离）
--    ⚠️ 先把下面的口令改掉，再执行；执行后把同一个口令写进项目 .env
-- ---------------------------------------------------------------------
DECLARE
  v_exists NUMBER;
BEGIN
  SELECT COUNT(*) INTO v_exists FROM all_users WHERE username = 'ASHARE';
  IF v_exists = 0 THEN
    EXECUTE IMMEDIATE q'[
      CREATE USER ashare
        IDENTIFIED BY "CHANGE_ME_Before_Use_2026"
        DEFAULT TABLESPACE users
        QUOTA UNLIMITED ON users
    ]';
    DBMS_OUTPUT.PUT_LINE('created user ASHARE');
  ELSE
    DBMS_OUTPUT.PUT_LINE('user ASHARE already exists, skipped');
  END IF;
END;
/

-- ---------------------------------------------------------------------
-- 2) 最小权限（只给建表、会话、序列、视图；不给 CREATE ANY / DBA）
--    包成一个匿名块：单条语句提交，避免客户端只执行了前半段
-- ---------------------------------------------------------------------
BEGIN
  EXECUTE IMMEDIATE 'GRANT CREATE SESSION  TO ashare';
  EXECUTE IMMEDIATE 'GRANT CREATE TABLE    TO ashare';
  EXECUTE IMMEDIATE 'GRANT CREATE SEQUENCE TO ashare';
  EXECUTE IMMEDIATE 'GRANT CREATE VIEW     TO ashare';
  DBMS_OUTPUT.PUT_LINE('grants applied');
END;
/

-- ---------------------------------------------------------------------
-- 3) 校验
-- ---------------------------------------------------------------------
SELECT username, account_status, default_tablespace
  FROM all_users
 WHERE username = 'ASHARE';

SELECT privilege
  FROM dba_sys_privs
 WHERE grantee = 'ASHARE'
 ORDER BY privilege;

-- =====================================================================
-- 执行方式（任选其一）
-- ---------------------------------------------------------------------
-- A. SQL Developer / DBeaver
--    连接：host=127.0.0.1, port=1521, service=FREEPDB1, user=system
--    打开本文件 → 全部执行（F5）
--
-- B. 容器内 sqlplus（Docker Desktop 已启动 oracle-free 容器时）
--    docker exec -i oracle-free sqlplus -s "sys/<你的SYS口令>@//localhost:1521/FREEPDB1 as sysdba" <<'SQL'
--    @/dev/stdin  -- 或把本文件 docker cp 进容器后再 @
--    SQL
--
-- C. Python（本机已装 oracledb，无需 Instant Client）
--    import oracledb
--    c = oracledb.connect(user="system", password="<SYSTEM口令>",
--                         dsn="127.0.0.1:1521/FREEPDB1")
--    然后逐条执行上面的语句（DECLARE 块需要整体提交）
--
-- 执行完在项目根目录 .env 里写：
--    ASHARE_DB_USER=ashare
--    ASHARE_DB_PASSWORD=<你设置的口令>
--    ASHARE_DB_DSN=127.0.0.1:1521/FREEPDB1
-- =====================================================================

-- =====================================================================
-- 排错
-- ---------------------------------------------------------------------
-- ORA-01045: user ASHARE does not have CREATE SESSION privilege
--   → CREATE USER 成功但 GRANT 没执行。单独执行第 2 段匿名块即可。
--
-- ORA-65096: invalid common user or role name
--   → 当前连的是 CDB$ROOT。先执行 ALTER SESSION SET CONTAINER = FREEPDB1;
--
-- 「已达到查询结束，后面不应该有任何其他文本」
--   → 客户端把多条语句当成一条提交了。用「运行脚本 (F5)」而不是
--     「运行语句 (Ctrl+Enter)」，或者一次只粘贴一个块再执行。
--
-- 授权是否生效，用 SYSTEM 查：
--   SELECT privilege FROM dba_sys_privs WHERE grantee = 'ASHARE';
-- 期望 4 行：CREATE SESSION / CREATE TABLE / CREATE SEQUENCE / CREATE VIEW
-- =====================================================================
