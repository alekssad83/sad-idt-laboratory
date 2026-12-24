# E13: the same tables with the package's own classification of t. Usage: Rscript rank_check.R SEED
suppressPackageStartupMessages(library(detectseparation))
a <- commandArgs(trailingOnly = TRUE); set.seed(as.integer(a[1]))
ORIGIN <- c(0, 2026, 6e4, 1e5, 1e6, 2460000, 1e7, 1e8, 1.76e9); TOL <- c(1e-4, 1e-6, 1e-7); EACH <- 20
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
      R[[length(R) + 1]] <- data.frame(kind, separated, table = k, n = nrow(d), origin = o, tol, outcome = if (is.null(f)) NA else f$outcome, size, cl = if (is.null(f)) "ERR" else as.character(f$classification["t"]), t = paste(d$i, collapse=","), y = paste(d$y, collapse=","))
    }
  }
}

R <- do.call(rbind, R); R$wrong <- is.na(R$outcome) | R$outcome != R$separated; al <- R$cl == "aliased"
print(with(R, table(tol, wrong, package_says = ifelse(al, "aliased", "not aliased"))))
cat("proxy size<1e-7 equals the package's own class in", sum(al == (R$size < 1e-7)), "of", nrow(R), "\n")
print(with(R, tapply(al & !separated, tol, sum)))
one <- function(tol) { g <- list(); for (nm in c("default","primal","dual")) g[[nm]] <- glm(c(0,0,1,1) ~ t, data=data.frame(t=1e7+c(0,1,3,5)), family=binomial(), method="detect_separation", control=c(list(tolerance=tol), if (nm!="default") list(implementation="lpSolveAPI", linear_program=nm)))$outcome; unlist(g) }
print(one(1e-6)); print(one(1e-7))
