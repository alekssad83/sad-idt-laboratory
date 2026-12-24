# E13: writes the 120 base tables of proposals.R. Usage: Rscript base_tables.R SEED OUT.tsv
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
  R[[length(R)+1]] <- data.frame(kind, separated, table = k, t = paste(base$i, collapse=","), y = paste(base$y, collapse=","), g = if (is.null(base$g)) "" else paste(base$g, collapse=","))
  for (o in c()) {
    d <- transform(base, t = o + i); form <- if (kind == "group") y ~ t + g else y ~ t
    size <- small(model.matrix(form, d))
    for (tol in TOL) {
      f <- tryCatch(suppressWarnings(do.call(glm, list(form, data = d, family = if (kind == "binomial") binomial() else poisson(), method = "detect_separation", control = list(tolerance = tol)))), error = function(e) NULL)
      R[[length(R) + 1]] <- data.frame(kind, separated, table = k, n = nrow(d), origin = o, tol, outcome = if (is.null(f)) NA else f$outcome, size)
    }
  }
}
write.table(do.call(rbind, R), a[2], sep="\t", quote=FALSE, row.names=FALSE)
