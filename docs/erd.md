# Entity relationship diagram

```mermaid
erDiagram
    field {
        integer field_id PK
        text field_code
        text field_name
        text location_type
    }
    facility {
        integer facility_id PK
        integer field_id FK
        text facility_code
        text facility_type
        integer is_manned
        integer visit_weekday
    }
    element_type {
        text element_type PK
        text description
        text default_envelope
        text failure_severity
    }
    test_requirement {
        text element_type PK
        text location_type PK
        integer interval_days
        real accept_liquid_ccmin
        real accept_gas_scfmin
    }
    well {
        integer well_id PK
        text well_name
        integer field_id FK
        integer facility_id FK
        text well_type
        text fluid_type
        integer h2s_flag
        text completion_date
        text well_status
    }
    casing_string {
        integer casing_id PK
        integer well_id FK
        integer string_order
        text string_type
        real od_in
        real weight_ppf
        text grade
        real setting_depth_ft
        real miyp_psi
        real collapse_psi
    }
    annulus {
        integer annulus_id PK
        integer well_id FK
        text annulus_name
        integer inner_casing_id FK
        integer outer_casing_id FK
        real mawop_psi
        text mawop_basis
    }
    barrier_element {
        integer element_id PK
        integer well_id FK
        text element_type FK
        text envelope
        integer annulus_id FK
        text manufacturer
        text install_date
        text removed_date
        integer replaces_element_id FK
    }
    data_load_batch {
        integer batch_id PK
        text source_system
        text source_file
        text loaded_at
        integer rows_received
        integer rows_loaded
        integer rows_rejected
    }
    well_daily_condition {
        integer well_id PK
        text condition_date PK
        integer is_flowing
        real wellhead_temp_f
        real thp_psi
        integer batch_id FK
    }
    annulus_pressure_reading {
        integer reading_id PK
        integer annulus_id FK
        text reading_date
        real pressure_psi
        text source
        integer batch_id FK
    }
    annulus_bleed_event {
        integer bleed_id PK
        integer annulus_id FK
        text bleed_date
        real start_psi
        real end_psi
        real bleed_hours
        text returns_type
        integer is_diagnostic
        real buildup_24h_psi
        text diagnosis
    }
    integrity_test {
        integer test_id PK
        integer element_id FK
        text test_date
        text due_date
        integer is_scheduled
        real leak_rate
        text leak_unit
        text result
    }
    anomaly {
        integer anomaly_id PK
        integer well_id FK
        integer element_id FK
        integer annulus_id FK
        text anomaly_type
        text envelope
        text severity
        text detected_date
        text closed_date
        text status
    }
    work_order {
        integer work_order_id PK
        integer anomaly_id FK
        text wo_type
        text raised_date
        text completed_date
        real cost_usd
        text wo_status
    }
    well_integrity_status {
        integer well_id PK
        text status_date PK
        text category
        text rule_code
        text rationale
    }
    audit_log {
        integer audit_id PK
        text table_name
        text record_key
        text action
        text changed_at
        text detail
    }
    dq_rule {
        text rule_id PK
        text dimension
        text table_name
        text description
        text severity
        integer excludes_from_analytics
        text data_owner
    }
    dq_exception {
        integer exception_id PK
        text rule_id FK
        text table_name
        integer record_id
        text record_ref
        text detail
        text run_date
    }
    report_param {
        integer param_id PK
        text as_of_date
        real monitor_threshold_psi
        real approach_ratio
    }
    annulus ||--o{ annulus_bleed_event : "annulus_id"
    annulus ||--o{ annulus_pressure_reading : "annulus_id"
    annulus ||--o{ anomaly : "annulus_id"
    annulus ||--o{ barrier_element : "annulus_id"
    anomaly ||--o{ work_order : "anomaly_id"
    barrier_element ||--o{ anomaly : "element_id"
    barrier_element ||--o{ integrity_test : "element_id"
    casing_string ||--o{ annulus : "inner_casing_id"
    casing_string ||--o{ annulus : "outer_casing_id"
    data_load_batch ||--o{ annulus_pressure_reading : "batch_id"
    data_load_batch ||--o{ well_daily_condition : "batch_id"
    dq_rule ||--o{ dq_exception : "rule_id"
    element_type ||--o{ barrier_element : "element_type"
    element_type ||--o{ test_requirement : "element_type"
    facility ||--o{ well : "facility_id"
    field ||--o{ facility : "field_id"
    field ||--o{ well : "field_id"
    well ||--o{ annulus : "well_id"
    well ||--o{ anomaly : "well_id"
    well ||--o{ barrier_element : "well_id"
    well ||--o{ casing_string : "well_id"
    well ||--o{ well_daily_condition : "well_id"
    well ||--o{ well_integrity_status : "well_id"
```
