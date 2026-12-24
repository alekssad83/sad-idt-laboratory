# E11: the smallest example. Usage: Rscript example.R
suppressPackageStartupMessages(library(detectseparation))
f <- function(t, y, fam) { d <- data.frame(t = t, y = y); o <- suppressWarnings(glm(y ~ t, data = d, family = fam, method = "detect_separation")); paste(o$outcome, paste(coef(o), collapse = ",")) }
y <- c(50, 0, 0, 0, 0)
for (s in c(0, 2000, 60000, 1e5, 1e6, 2460000, 1.76e9)) cat("poisson start", s, ":", f(s + 0:4, y, poisson()), "\n")
b <- c(0, 0, 0, 1, 1, 1)
for (s in c(0, 2000, 60000, 1e5, 1e6, 2460000, 1.76e9)) cat("binomial start", s, ":", f(s + 0:5, b, binomial()), "\n")
for (tol in c(1e-4, 1e-6, 1e-8)) { d <- data.frame(t = 2460000 + 0:4, y = y); cat("JD, tolerance", tol, glm(y ~ t, data = d, family = poisson(), method = "detect_separation", tolerance = tol)$outcome, "\n") }
