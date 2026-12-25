FROM liquibase/liquibase:5.0.5
RUN lpm add postgresql --global
COPY backend/db/changelog /liquibase/changelog
