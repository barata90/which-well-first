import { mountModel } from '../model.js';
import { mountSql } from '../sql-lab.js';
mountModel(document.getElementById('model'), {"report_param": 1, "source_file": 4, "well": 50378, "steel": 49, "steel_alias": 977, "casing_section": 34465, "casing_string": 10260, "annulus": 6887, "daily_reading": 7873, "shut_in_test": 71, "resolution": 22, "integrity_case": 54288, "priority_rule": 13, "dq_rule": 12, "dq_finding": 19038});
mountSql(document.getElementById('sql')).run();
