# E13: the two changes the author of detectseparation is considering (issue 30), on simulated tables.
#   1. a stricter tolerance;  2. a warning when a column is numerically collinear with the intercept.
# Usage: Rscript proposals.R SEED OUT.tsv
# The truth follows from exact rules on the integer times, not from the package:
#   poisson : separated if and only if all events lie at the first (or all at the last) time
#   binomial: separated if and only if the times of the 0s and the 1s do not cross
#   group   : two groups; separated tables have events at the first time only, the others only positive counts
suppressPackageStartupMessages(library(detectseparation))
a <- commandArgs(trailingOnly = TRUE); set.seed(as.integer(a[1]))
ORIGIN <- c(0, 2026, 6e4, 1e5, 1e6, 2460000, 1e7, 1e8, 1.76e9); TOL <- c(1e-4, 1e-5, 1e-6, 1e-7, 1e-8, 1e-10); EACH <- 20
draw <- function(kind, separated) repeat {
  n <- sample(4:40, 1); i <- cumsum(c(0, sample(1:3, n - 1, TRUE)))
  if (kind == "binomial") {
    y <- if (separated) as.integer(i > i[sample(n - 1, 1)]) else rbinom(n, 1, plogis((i - mean(i)) / sd(i)))
    if (length(unique(y)) < 2) next
    lo <- i[y == 0]; hi <- i[y == 1]
    if ((max(lo) <= min(hi) || max(hi) <= min(lo)) != separated) next
    return(data.frame(i = i, y = y))
  }
  g <- if (kind == "group") rep_len(0:1, n) else rep(0L, n)
  if (kind == "group") i <- i[pmax(1, ceiling(seq_len(n) / 2))]             # both groups share the times
  y <- if (separated) ifelse(i == 0, sample(1:500, n, TRUE), 0L) else rpois(n, 300 * exp(-runif(1, .02, .3) * i)) + (kind == "group")
  if (kind == "group" && (n %% 2 || n < 6)) next
  used <- unique(i[y > 0])
  if ((length(used) == 1 && used %in% range(i)) != separated) next
  return(data.frame(i = i, y = y, g = g))
}
small <- function(X) min(sapply(seq_len(ncol(X))[-1], function(j) { x <- X[, j] / max(abs(X[, j])); sqrt(sum(qr.resid(qr(X[, -j, drop = FALSE] %*% diag(1 / apply(abs(X[, -j, drop = FALSE]), 2, max), ncol(X) - 1), tol = 0), x)^2) / sum(x^2)) }))
R <- list()
for (kind in c("poisson", "binomial", "group")) for (separated in c(TRUE, FALSE)) for (k in seq_len(EACH)) {
  base <- draw(kind, separated)
  for (o in ORIGIN) {
    d <- transform(base, t = o + i); form <- if (kind == "group") y ~ t + g else y ~ t
    size <- small(model.matrix(form, d))
    for (tol in TOL) {
      f <- tryCatch(suppressWarnings(do.call(glm, list(form, data = d, family = if (kind == "binomial") binomial() else poisson(), method = "detect_separation", control = list(tolerance = tol)))), error = function(e) NULL)
      R[[length(R) + 1]] <- data.frame(kind, separated, table = k, n = nrow(d), origin = o, tol, outcome = if (is.null(f)) NA else f$outcome, size)
    }
  }
}
R <- do.call(rbind, R); R$wrong <- is.na(R$outcome) | R$outcome != R$separated
write.table(R, a[2], sep = "\t", quote = FALSE, row.names = FALSE)
T <- length(unique(paste(R$kind, R$separated, R$table, R$origin)))
cat("detectseparation", as.character(packageVersion("detectseparation")), "-", R.version.string, "\n", T, "tables,", length(TOL), "tolerances\n")
S <- subset(R, separated); N <- subset(R, !separated)
cat("\n1. Separation missed, of", nrow(S) / length(TOL) / length(ORIGIN), "separated tables per origin\n"); print(with(S, tapply(wrong, list(tolerance = format(tol), origin = origin), sum)))
cat("\n   by model\n"); print(with(S, tapply(wrong, list(tolerance = format(tol), model = kind), sum)))
cat("\n2. False alarms, of", nrow(N) / length(TOL), "tables without separation\n"); print(with(N, tapply(wrong, format(tol), sum)))
cat("\n3. A warning when the part of a column that the other columns do not explain is below a limit (relative length)\n")
cat("   missed = wrong and no warning; warned = all tables that get the warning\n")
for (tol in c(1e-4, 1e-6, 1e-8)) for (limit in c(1e-3, 1e-4, 1e-5, 1e-6, 1e-7, 1e-8)) { b <- R[R$tol == tol, ]; w <- b$size < limit; cat(sprintf("   tolerance %g  warning below %g : wrong %3d  missed %3d  warned %4d of %d\n", tol, limit, sum(b$wrong), sum(b$wrong & !w), sum(w), nrow(b))) }

miss <- function(tol, o) sum(S$wrong[S$tol == tol & S$origin %in% o]); left <- function(tol) { b <- R[R$tol == tol, ]; sum(b$wrong & b$size >= 1e-7) }
check <- c(H13.1 = miss(1e-6, ORIGIN[ORIGIN <= 1e7]) == 0, H13.2 = all(sapply(c(1e-7, 1e-8, 1e-10), miss, ORIGIN) == miss(1e-6, ORIGIN)),
           H13.3 = all(S$wrong[S$origin == 1.76e9]), H13.4 = !any(N$wrong), H13.5 = left(1e-6) == 0, H13.6 = left(1e-4) > 0)
cat("\nExpectations:\n"); cat(paste(names(check), ifelse(check, "yes", "NO")), sep = "\n"); cat(sum(check), "of", length(check), "as expected\n")
