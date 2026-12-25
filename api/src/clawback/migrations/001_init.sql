-- Every table that belongs to a business carries its id, and PostgreSQL itself refuses to show or change
-- another business's rows (see the policies at the end). Forgetting a WHERE can't leak anything.
--
-- Some links are only checked at the end of a transaction (DEFERRED). Otherwise a business couldn't be deleted,
-- because its suppliers would go before the invoices that point to them.

-- The time for the business of this transaction. The sample restaurant for visitors stays on one day in December, because
-- the dates on its photographed invoices can't move along. For everybody else this is now().
CREATE FUNCTION business_now() RETURNS timestamptz LANGUAGE sql STABLE AS $$
    SELECT now() + coalesce(nullif(current_setting('app.clock', true), ''), '0')::interval
$$;

-- The time to claim runs from the delivery. That is when the invoice was added, or the end of the day that is printed
-- on it if it was added later. A photo of an old invoice doesn't get new time.
CREATE FUNCTION claim_deadline(added timestamptz, printed date, hours int) RETURNS timestamptz LANGUAGE sql STABLE AS $$
    SELECT least(added, (printed + 1)::timestamp AT TIME ZONE 'UTC') + hours * interval '1 hour'
$$;

CREATE TABLE users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL,
    name text NOT NULL,
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX users_email ON users (lower(email));

CREATE TABLE businesses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    currency char(3) NOT NULL DEFAULT 'GBP',
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,  -- demo businesses only
    clock interval NOT NULL DEFAULT '0'  -- see business_now()
);

CREATE TABLE members (
    business_id uuid NOT NULL REFERENCES businesses ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('owner', 'staff')),
    reminders boolean NOT NULL DEFAULT true,  -- an email when a claim is about to run out
    PRIMARY KEY (business_id, user_id)
);

CREATE TABLE sessions (
    token_hash bytea PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    business_id uuid NOT NULL REFERENCES businesses ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE TABLE resets (  -- links for people who forgot their password
    token_hash bytea PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE TABLE attempts (  -- counts sign-ins, uploads and demos, to slow down abuse
    key text NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX attempts_recent ON attempts (key, at);

CREATE TABLE suppliers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses ON DELETE CASCADE,
    name text NOT NULL,
    email text,
    claim_hours int NOT NULL DEFAULT 48 CHECK (claim_hours BETWEEN 1 AND 2160),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (business_id, id)
);
CREATE UNIQUE INDEX suppliers_name ON suppliers (business_id, lower(name));

CREATE TABLE products (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    name text NOT NULL,
    unit text,
    is_charge boolean NOT NULL DEFAULT false,  -- a surcharge or delivery fee, not something you can count
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, supplier_id) REFERENCES suppliers (business_id, id) ON DELETE CASCADE
);

CREATE TABLE product_keys (  -- the ways a supplier writes the same product
    business_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    key text NOT NULL,
    product_id uuid NOT NULL,
    PRIMARY KEY (supplier_id, key),
    FOREIGN KEY (business_id, product_id) REFERENCES products (business_id, id) ON DELETE CASCADE
);

CREATE TABLE prices (  -- an agreed price holds until the next one starts, so two can never overlap
    business_id uuid NOT NULL,
    product_id uuid NOT NULL,
    starts date NOT NULL,
    amount numeric(12, 4) NOT NULL CHECK (amount >= 0),
    agreed boolean NOT NULL,  -- false: nobody agreed to it, it's just what an invoice said
    PRIMARY KEY (product_id, starts),
    FOREIGN KEY (business_id, product_id) REFERENCES products (business_id, id) ON DELETE CASCADE
);

CREATE TABLE documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses ON DELETE CASCADE,
    sha256 bytea NOT NULL,
    media_type text NOT NULL,
    content bytea NOT NULL,
    uploaded_by uuid REFERENCES users ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT business_now(),
    UNIQUE (business_id, id),
    UNIQUE (business_id, sha256)  -- the same file twice is the same document
);

CREATE TABLE pages (  -- the pictures that people see
    business_id uuid NOT NULL,
    document_id uuid NOT NULL,
    number int NOT NULL,
    width int NOT NULL,
    height int NOT NULL,
    jpeg bytea NOT NULL,  -- always made by us, because an uploaded photo also says where and with what it was taken
    PRIMARY KEY (document_id, number),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id) ON DELETE CASCADE
);

CREATE TABLE jobs (
    document_id uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'running', 'done', 'failed')),
    attempts int NOT NULL DEFAULT 0,
    run_after timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz,
    lease uuid,
    error text,
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id) ON DELETE CASCADE
);
CREATE INDEX jobs_ready ON jobs (run_after) WHERE status IN ('waiting', 'running');

CREATE TABLE invoices (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    document_id uuid NOT NULL UNIQUE,
    supplier_id uuid,
    supplier_text text,  -- what the paper says
    number text,
    number_key text,  -- the number without anything a camera could confuse
    day date,
    is_credit boolean NOT NULL DEFAULT false,
    goods numeric(12, 2),
    tax numeric(12, 2),
    total numeric(12, 2),
    status text NOT NULL CHECK (status IN ('review', 'checked', 'copy')),
    copy_of uuid,  -- the same piece of paper, photographed again
    doubts jsonb NOT NULL DEFAULT '[]',
    text text NOT NULL DEFAULT '',
    version int NOT NULL DEFAULT 1,  -- goes up with every change, so two people can't overwrite each other
    created_at timestamptz NOT NULL DEFAULT business_now(),
    UNIQUE (business_id, id),
    FOREIGN KEY (business_id, document_id) REFERENCES documents (business_id, id) ON DELETE CASCADE,
    FOREIGN KEY (business_id, supplier_id) REFERENCES suppliers (business_id, id) DEFERRABLE INITIALLY DEFERRED,
    CHECK ((status = 'copy') = (copy_of IS NOT NULL)),
    CHECK (status = 'review' OR supplier_id IS NOT NULL)
);
CREATE INDEX invoices_recent ON invoices (business_id, created_at DESC, id DESC);
CREATE INDEX invoices_same ON invoices (supplier_id, number_key);

CREATE TABLE lines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    position int NOT NULL,
    product_id uuid,
    code text,
    description text NOT NULL,
    unit text,
    quantity numeric(12, 3),
    price numeric(12, 4),
    discount numeric(5, 2),
    total numeric(12, 2),
    received numeric(12, 3),  -- empty means everything arrived
    shortage text CHECK (shortage IN ('missing', 'damaged', 'wrong', 'poor')),  -- why it's less, if somebody said so
    page int NOT NULL DEFAULT 0,
    box jsonb,
    doubts jsonb NOT NULL DEFAULT '[]',
    UNIQUE (business_id, id),
    UNIQUE (invoice_id, position),
    FOREIGN KEY (business_id, invoice_id) REFERENCES invoices (business_id, id) ON DELETE CASCADE,
    FOREIGN KEY (business_id, product_id) REFERENCES products (business_id, id) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX lines_product ON lines (product_id);

CREATE TABLE proofs (  -- a photo of what was damaged or missing
    line_id uuid PRIMARY KEY,
    business_id uuid NOT NULL,
    jpeg bytea NOT NULL,
    FOREIGN KEY (business_id, line_id) REFERENCES lines (business_id, id) ON DELETE CASCADE
);

CREATE TABLE claims (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'sent', 'settled', 'closed')),
    amount numeric(12, 2) NOT NULL CHECK (amount >= 0),
    deadline timestamptz NOT NULL,
    reminded_at timestamptz,
    sent_at timestamptz,
    opened_at timestamptz,  -- when the supplier's page was first opened
    chased_at timestamptz,
    message text,
    answer text CHECK (answer IN ('accepted', 'disputed')),  -- from the supplier's own page
    answer_text text,
    answered_at timestamptz,
    closed_reason text,
    created_at timestamptz NOT NULL DEFAULT business_now(),
    UNIQUE (business_id, id),
    UNIQUE (invoice_id),
    FOREIGN KEY (business_id, supplier_id) REFERENCES suppliers (business_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (business_id, invoice_id) REFERENCES invoices (business_id, id) ON DELETE CASCADE
);
CREATE INDEX claims_open ON claims (business_id, status, deadline);

CREATE TABLE claim_links (  -- lets a supplier open one claim without an account
    token text PRIMARY KEY,
    business_id uuid NOT NULL,
    claim_id uuid NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (business_id, claim_id) REFERENCES claims (business_id, id) ON DELETE CASCADE
);

CREATE TABLE invites (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash bytea NOT NULL UNIQUE,
    business_id uuid NOT NULL REFERENCES businesses ON DELETE CASCADE,
    created_by uuid NOT NULL REFERENCES users ON DELETE CASCADE,  -- an invitation doesn't outlive its maker's access
    role text NOT NULL CHECK (role IN ('owner', 'staff')),
    expires_at timestamptz NOT NULL
);

CREATE TABLE problems (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    line_id uuid,
    kind text NOT NULL CHECK (kind IN ('price', 'short', 'sum', 'charge', 'footing', 'rise', 'twice')),
    amount numeric(12, 2) NOT NULL CHECK (amount > 0),
    detail jsonb NOT NULL DEFAULT '{}',
    state text NOT NULL CHECK (state IN ('claimed', 'asking', 'dropped')),
    UNIQUE NULLS NOT DISTINCT (invoice_id, line_id, kind),
    FOREIGN KEY (business_id, invoice_id) REFERENCES invoices (business_id, id) ON DELETE CASCADE,
    FOREIGN KEY (business_id, line_id) REFERENCES lines (business_id, id) ON DELETE CASCADE
);

CREATE INDEX problems_twice ON problems ((detail->>'id')) WHERE kind = 'twice';

CREATE TABLE credits (  -- money that came back. One credit note can settle several claims.
    business_id uuid NOT NULL,
    claim_id uuid NOT NULL,
    note_id uuid NOT NULL,
    amount numeric(12, 2) NOT NULL CHECK (amount > 0),
    created_at timestamptz NOT NULL DEFAULT business_now(),
    PRIMARY KEY (claim_id, note_id),
    FOREIGN KEY (business_id, claim_id) REFERENCES claims (business_id, id) ON DELETE CASCADE,
    FOREIGN KEY (business_id, note_id) REFERENCES invoices (business_id, id) ON DELETE CASCADE
);

CREATE TABLE events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses ON DELETE CASCADE,
    at timestamptz NOT NULL DEFAULT business_now(),
    actor text NOT NULL,
    kind text NOT NULL,
    invoice_id uuid,
    data jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX events_recent ON events (business_id, id DESC);

-- "FORCE" makes the policies apply to the owner of the tables too, which is who the app signs in as.
DO $$
DECLARE name text;
BEGIN
    FOREACH name IN ARRAY ARRAY['suppliers', 'products', 'product_keys', 'prices', 'documents', 'pages', 'invoices',
                                'lines', 'proofs', 'claims', 'problems', 'credits', 'events'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', name);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', name);
        EXECUTE format('CREATE POLICY own_rows ON %I USING (business_id = nullif(current_setting(''app.business'', true), '''')::uuid)', name);
    END LOOP;
END $$;
