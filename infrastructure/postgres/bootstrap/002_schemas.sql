-- PerodeAI Commerce
-- Infrastructure bootstrap: domain schemas

-- Shared platform
CREATE SCHEMA platform
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA identity
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA tenancy
    AUTHORIZATION perodeai_owner;


-- Commercial domains
CREATE SCHEMA commerce_catalog
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA commerce_sales
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA commerce_inventory
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA commerce_finance
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA commerce_crm 
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA commerce_procurement
    AUTHORIZATION perodeai_owner;


-- Intelligence domains
CREATE SCHEMA analytics
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA ml
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA decisions
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA ai
    AUTHORIZATION perodeai_owner;

-- Governance and operations
CREATE SCHEMA governance
    AUTHORIZATION perodeai_owner;

CREATE SCHEMA operations
    AUTHORIZATION perodeai_owner;

-- Schema metadata
COMMENT ON SCHEMA platform IS
    'Shared platform infrastructure and framework metadata.';

COMMENT ON SCHEMA identity IS
    'User identity and authenication infrastructure';

COMMENT ON SCHEMA tenancy IS
    'Organizations, memberships and tenant access boundaries.';

COMMENT ON SCHEMA commerce_catalog IS
    'Products, variants, categories and commercial pricing.';

COMMENT ON SCHEMA commerce_sales IS
    'Sales, orders, returns and commercial transactions.';

COMMENT ON SCHEMA commerce_inventory IS
    'Inventory movements, reservations and stock management.';

COMMENT ON SCHEMA commerce_finance IS
    'Payments, expenses, liabilities and financial records.';

COMMENT ON SCHEMA commerce_crm IS
    'Customers, suppliers and customer relationships.';

COMMENT ON SCHEMA commerce_procurement IS
    'Supplier purchasing, receiving and procurement accounting.';

COMMENT ON SCHEMA analytics IS
    'Business metrics and analytical data products.';

COMMENT ON SCHEMA ml IS
    'Machine learning lifecycle and predictive intelligence.';

COMMENT ON SCHEMA decisions IS
    'Recommendations and prescriptive inteliigence.';

COMMENT ON SCHEMA ai IS
    'Generative AI and tenant-specific knowledge infrastructure.';

COMMENT ON SCHEMA governance IS
    'Availability, security and compliance records.';

COMMENT ON SCHEMA operations IS
    'Internal jobs, integrations and operational reliability.';