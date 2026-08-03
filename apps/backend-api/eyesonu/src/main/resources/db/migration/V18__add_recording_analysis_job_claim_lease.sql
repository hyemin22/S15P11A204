ALTER TABLE `analysis_jobs`
    ADD COLUMN `claimed_by` VARCHAR(100) NULL AFTER `started_at`,
    ADD COLUMN `claim_expires_at` DATETIME(6) NULL AFTER `claimed_by`,
    ADD KEY `ix_analysis_jobs_claim_lease` (`status`, `claim_expires_at`);
