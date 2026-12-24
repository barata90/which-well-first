import io.github.spannm.jackcess.*;
import io.github.spannm.jackcess.Database.FileFormat;

import java.io.BufferedReader;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.sql.*;
import java.time.LocalDate;
import java.util.*;

/**
 * Writes a Microsoft Access 2010+ file (.accdb) from a plain spec and tab-separated data, with primary keys, unique
 * indexes and enforced relationships. Then opens it again through UCanAccess and runs the Access SQL of queries.sql.
 *
 *   java BuildAccess build  spec.txt data_folder out.accdb
 *   java BuildAccess query  out.accdb queries.sql answers_folder
 */
public class BuildAccess {
    record Col(String name, String type, boolean required) { }
    static class Tab { String name; List<Col> cols = new ArrayList<>(); String[] pk; List<String[]> unique = new ArrayList<>(), index = new ArrayList<>(), fk = new ArrayList<>(); }

    public static void main(String[] a) throws Exception {
        if (a[0].equals("build")) build(Path.of(a[1]), Path.of(a[2]), new File(a[3]));
        else query(new File(a[1]), Path.of(a[2]), Path.of(a[3]));
    }

    static List<Tab> spec(Path p) throws Exception {
        List<Tab> out = new ArrayList<>();
        Tab t = null;
        for (String line : Files.readAllLines(p)) {
            String[] w = line.trim().split("\\s+");
            switch (w[0]) {
                case "TABLE" -> { t = new Tab(); t.name = w[1]; out.add(t); }
                case "COL" -> t.cols.add(new Col(w[1], w[2], w.length > 3));
                case "PK" -> t.pk = Arrays.copyOfRange(w, 1, w.length);
                case "UNIQUE" -> t.unique.add(Arrays.copyOfRange(w, 1, w.length));
                case "INDEX" -> t.index.add(Arrays.copyOfRange(w, 1, w.length));
                case "FK" -> t.fk.add(Arrays.copyOfRange(w, 1, w.length));      // column, parent table, parent column
                default -> { }
            }
        }
        return out;
    }

    static void build(Path specFile, Path data, File target) throws Exception {
        List<Tab> tabs = spec(specFile);
        Files.deleteIfExists(target.toPath());
        try (Database db = DatabaseBuilder.create(FileFormat.V2010, target)) {
            for (Tab t : tabs) {
                TableBuilder tb = new TableBuilder(t.name);
                for (Col c : t.cols) {
                    ColumnBuilder cb = new ColumnBuilder(c.name());
                    switch (c.type()) {
                        case "LONG" -> cb.withType(DataType.LONG);
                        case "DOUBLE" -> cb.withType(DataType.DOUBLE);
                        case "DATE" -> cb.withType(DataType.SHORT_DATE_TIME);
                        case "BOOL" -> cb.withType(DataType.BOOLEAN);
                        case "MEMO" -> cb.withType(DataType.MEMO);
                        default -> cb.withType(DataType.TEXT).withLengthInUnits(Integer.parseInt(c.type().substring(4)));
                    }
                    if (c.required()) cb.withProperty(PropertyMap.REQUIRED_PROP, true);
                    tb.addColumn(cb);
                }
                tb.addIndex(new IndexBuilder(IndexBuilder.PRIMARY_KEY_NAME).withColumns(t.pk).withPrimaryKey());
                int k = 0;
                for (String[] u : t.unique) tb.addIndex(new IndexBuilder("uq_" + t.name + ++k).withColumns(u).withUnique());
                for (String[] i : t.index) tb.addIndex(new IndexBuilder("ix_" + t.name + ++k).withColumns(i));
                Table table = tb.toTable(db);
                try (BufferedReader r = Files.newBufferedReader(data.resolve(t.name + ".tsv"), StandardCharsets.UTF_8)) {
                    List<Object[]> batch = new ArrayList<>();
                    for (String line; (line = r.readLine()) != null; ) {
                        String[] f = line.split("\t", -1);
                        Object[] row = new Object[f.length];
                        for (int c = 0; c < f.length; c++) row[c] = value(f[c], t.cols.get(c).type());
                        batch.add(row);
                        if (batch.size() == 5000) { table.addRows(batch); batch.clear(); }
                    }
                    table.addRows(batch);
                }
                System.out.println(t.name + "\t" + table.getRowCount());
            }
            for (Tab t : tabs) for (String[] fk : t.fk)
                new RelationshipBuilder(fk[1], t.name).addColumns(fk[2], fk[0]).withReferentialIntegrity().toRelationship(db);
            System.out.println("relationships\t" + db.getRelationships().size());
        }
    }

    static Object value(String s, String type) {
        if (s.equals("\\N")) return null;
        return switch (type) {
            case "LONG" -> (int) Double.parseDouble(s);
            case "DOUBLE" -> Double.parseDouble(s);
            case "DATE" -> LocalDate.parse(s).atStartOfDay();
            case "BOOL" -> s.startsWith("1");
            default -> s;
        };
    }

    static void query(File accdb, Path sql, Path out) throws Exception {
        Files.createDirectories(out);
        try (Connection c = DriverManager.getConnection("jdbc:ucanaccess://" + accdb.getAbsolutePath() + ";memory=true;immediatelyReleaseResources=true"); Statement st = c.createStatement()) {
            for (String part : Files.readString(sql).split("(?m)^-- name: ")) {
                if (part.isBlank() || part.startsWith("--")) continue;
                String name = part.substring(0, part.indexOf('\n')).trim(), body = part.substring(part.indexOf('\n')).replaceAll("(?m)^\\s*--.*$", "").trim().replaceAll(";\\s*$", "");
                int n = 0;
                try (ResultSet r = st.executeQuery(body); var w = Files.newBufferedWriter(out.resolve(name + ".tsv"))) {
                    int k = r.getMetaData().getColumnCount();
                    while (r.next()) { StringJoiner j = new StringJoiner("\t"); for (int i = 1; i <= k; i++) j.add(String.valueOf(r.getObject(i))); w.write(j + "\n"); n++; }
                }
                System.out.println(name + "\t" + n);
            }
            boolean refused = false;
            try { st.executeUpdate("INSERT INTO integrity_case (case_id, source_id, source_row, well_id, case_type, severity, reported_on, resolution_code) VALUES (-1, 1, -1, -99, 'VENT FLOW', 'SERIOUS', #2026-01-01#, 'NONE')"); }
            catch (SQLException e) { refused = true; }
            System.out.println("orphan case refused\t" + refused);
        }
    }
}
