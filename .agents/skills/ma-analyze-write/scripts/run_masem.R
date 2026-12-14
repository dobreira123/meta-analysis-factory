# Meta-analytic structural equation modeling: two-stage SEM (TSSEM; Cheung, 2015) with metaSEM.
#
# Requires R >= 4.2 and: install.packages(c("metaSEM", "readr", "MASS"))
#
# Usage (from the research project folder):
#   Rscript <SKILL_DIR>/scripts/run_masem.R --input outputs/stats/masem_input_long.csv \
#       --vars "IQ,PEOU,PU,TRUST,SAT,INT" --model outputs/masem/model_A.lavaan \
#       [--indirect outputs/masem/indirect_A.txt] --name A --out-dir outputs/stats [--seed 20261209]
#
# --input    long file written by run_meta_analysis.py (study_id, A, B, r, N): r-only main data,
#            one effect per study x pair.
# --vars     observed variables (construct codes) in the model, comma-separated.
# --model    text file with lavaan syntax. Label the paths you need for indirect effects, e.g.
#              PU  ~ b_PEOU_PU*PEOU
#              INT ~ b_PU_INT*PU + b_SAT_INT*SAT
#            Exogenous variables: fix their variances to 1 and free their covariance, e.g.
#              IQ ~~ PEOU ; IQ ~~ 1*IQ ; PEOU ~~ 1*PEOU
# --indirect optional text file, one effect per line:  name = expression of path labels, e.g.
#              ind_PU_SAT_INT = b_PU_SAT * b_SAT_INT
#            Monte Carlo 95% CI with 20,000 draws (MacKinnon et al., 2004).
#
# Outputs (prefix masem_<name>_): stage1_R.csv (pooled correlation matrix), stage1_k.csv (studies per cell),
# stage2_paths.csv, indirect.csv (if --indirect), fit.csv, summary.txt.
#
# Before fitting, check stage1_k.csv: cells with k = 0 make the model non-identifiable; cells with very
# small k (e.g. < 3) should be reported as a limitation or the model split into sub-models.

suppressPackageStartupMessages({ library(metaSEM); library(readr) })

args <- commandArgs(trailingOnly = TRUE)
opt <- list(seed = "20261209", `out-dir` = "outputs/stats")
i <- 1
while (i <= length(args)) {
  key <- sub("^--", "", args[i]); opt[[key]] <- args[i + 1]; i <- i + 2
}
for (req in c("input", "vars", "model", "name")) {
  if (is.null(opt[[req]])) stop(sprintf("missing --%s (see header of run_masem.R)", req))
}
vars <- trimws(strsplit(opt$vars, ",")[[1]])
out <- function(suffix) file.path(opt$`out-dir`, sprintf("masem_%s_%s", opt$name, suffix))
dir.create(opt$`out-dir`, showWarnings = FALSE, recursive = TRUE)

d0 <- read_csv(opt$input, show_col_types = FALSE)
d0$study_id <- as.character(d0$study_id)
d <- d0[d0$A %in% vars & d0$B %in% vars, ]

# Build one correlation matrix per study (NA where the study did not report the cell)
mats <- list(); ns <- c()
for (s in unique(d$study_id)) {
  x <- d[d$study_id == s, ]
  m <- matrix(NA, length(vars), length(vars), dimnames = list(vars, vars)); diag(m) <- 1
  for (j in seq_len(nrow(x))) { m[x$A[j], x$B[j]] <- x$r[j]; m[x$B[j], x$A[j]] <- x$r[j] }
  present <- vars[colSums(!is.na(m)) > 1]
  if (length(present) < 2) next
  m[!(vars %in% present), ] <- NA; m[, !(vars %in% present)] <- NA
  mats[[s]] <- m; ns[s] <- max(x$N)
}
cat(sprintf("Model %s: %d studies, total N = %d\n", opt$name, length(mats), sum(ns)))
if (length(mats) < 3) stop("Fewer than 3 studies contribute to this model.")

kmat <- pattern.na(mats, show.na = FALSE)
write.csv(kmat, out("stage1_k.csv"))
if (any(kmat[upper.tri(kmat)] == 0)) {
  stop("Some variable pairs have k = 0 (see stage1_k.csv); drop a variable or split the model.")
}

st1 <- tssem1(mats, ns, method = "REM", RE.type = "Diag")
if (!(st1$mx.fit$output$status[[1]] %in% c(0, 1))) st1 <- rerun(st1)
s1 <- summary(st1)
R <- vec2symMat(coef(st1, select = "fixed"), diag = FALSE); dimnames(R) <- list(vars, vars)
write.csv(R, out("stage1_R.csv"))

model <- paste(readLines(opt$model, warn = FALSE), collapse = "\n")
RAM <- lavaan2RAM(model, obs.variables = vars)
st2 <- tssem2(st1, RAM = RAM, intervals.type = "z")
if (!(st2$mx.fit$output$status[[1]] %in% c(0, 1))) st2 <- rerun(st2)
s2 <- summary(st2)
write.csv(as.data.frame(s2$coefficients), out("stage2_paths.csv"))

if (!is.null(opt$indirect)) {
  lines <- trimws(readLines(opt$indirect, warn = FALSE))
  lines <- lines[nchar(lines) > 0 & !startsWith(lines, "#")]
  bad <- lines[!grepl("^[A-Za-z][A-Za-z0-9_.]*\\s*=\\s*[A-Za-z0-9_.+*/() \t-]+$", lines)]
  if (length(bad) > 0) stop("--indirect lines may only contain 'name = expression' with path labels, numbers, + - * / and ( ). ",
                            "Rejected: ", paste(bad, collapse = " | "))
  allowed <- c(names(coef(st2)), "+", "-", "*", "/", "(")
  for (l in lines) {
    syms <- all.names(parse(text = trimws(sub("^[^=]+=", "", l)))[[1]])
    syms <- syms[is.na(suppressWarnings(as.numeric(syms)))]
    unknown <- setdiff(syms, allowed)
    if (length(unknown) > 0) stop("Unknown name(s) in --indirect line '", l, "': ", paste(unknown, collapse = ", "),
                                  ". Use the path labels defined in the model file.")
  }
  algebras <- setNames(lapply(lines, function(l) parse(text = trimws(sub("^[^=]+=", "", l)))[[1]]),
                       trimws(sub("=.*$", "", lines)))
  set.seed(as.integer(opt$seed))
  est <- coef(st2); V <- vcov(st2)
  draws <- MASS::mvrnorm(20000, mu = est, Sigma = V)
  ind <- t(sapply(names(algebras), function(nm) {
    f <- algebras[[nm]]
    pt <- eval(f, as.list(est)); sm <- apply(draws, 1, function(x) eval(f, as.list(x)))
    c(Estimate = pt, LL = unname(quantile(sm, .025)), UL = unname(quantile(sm, .975)))
  }))
  write.csv(ind, out("indirect.csv"))
}

st <- s2$stat
fit <- data.frame(model = opt$name, k = length(mats), N_total = sum(ns), N_harmonic_used = st["Sample size", 1],
                  chisq = st["Chi-square of target model", 1], df = st["DF of target model", 1],
                  p = st["p value of target model", 1], RMSEA = st["RMSEA", 1], SRMR = st["SRMR", 1],
                  CFI = st["CFI", 1], TLI = st["TLI", 1],
                  status1 = st1$mx.fit$output$status[[1]], status2 = st2$mx.fit$output$status[[1]])
write.csv(fit, out("fit.csv"), row.names = FALSE)
if (!all(c(fit$status1, fit$status2) %in% c(0, 1))) {
  cat("WARNING: optimizer status not 0/1; results may be unreliable.\n")
}
sink(out("summary.txt")); print(s1); print(s2); sink()
cat(sprintf("Fit: chisq(%d) = %.2f, RMSEA = %.3f, SRMR = %.3f, CFI = %.3f\n", fit$df, fit$chisq, fit$RMSEA, fit$SRMR, fit$CFI))
cat("Saved to", opt$`out-dir`, "\n")
