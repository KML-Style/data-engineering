# data-engineering
## Gold Layer

This layer contains the analytical star schema for the target model:

- One fact table: `Fact_Declaration`.
- Six dimensions: `Dim_Person`, `Dim_Club`, `Dim_Game`, `Dim_Competition`, `Dim_Media`, and `Dim_Date`.
- One additional dimension: `Dim_Cliche`.
- One association table: `Association_Declaration_Cliche`.

The [create.sql](gold/create.sql) script creates the PostgreSQL tables, foreign keys, constraints, and indexes.

Run it with `psql`:

```bash
psql -d <database> -f gold/create.sql
```
