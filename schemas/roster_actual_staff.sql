begin;

create table if not exists public.roster_actual_staff (
    station_id bigint not null,
    station_name text,
    event_date date not null,
    event_id text not null,
    slot_code text,
    staff_key text not null,
    biz_staff_id text,
    staff_id text,
    id text,
    staff_name text,
    agency_name text,
    contract_type_name text,
    clock_in_vn timestamptz,
    clock_out_vn timestamptz,
    attendance_status text not null,
    counted_in_actual boolean not null,
    fetched_at timestamptz not null,
    primary key (station_id, event_id, staff_key)
);

alter table public.roster_actual_staff enable row level security;
revoke all on table public.roster_actual_staff from public, anon, authenticated;
grant select, insert, update on table public.roster_actual_staff to service_role;
notify pgrst, 'reload schema';

commit;
