# E11: detectseparation, then glm, on every table. Usage: Rscript pair.R CASE_FOLDER OUT.tsv FACTORS.tsv
suppressPackageStartupMessages(library(detectseparation))
stopifnot(packageVersion("detectseparation") == "0.5.0")
args <- commandArgs(trailingOnly = TRUE)
clean <- function(s) substr(gsub("[\t\r\n]+", " ", s), 1, 160)
quiet <- function(expr) {                       # value, warnings and error of one call
  seen <- character(0)
  value <- tryCatch(withCallingHandlers(expr, warning = function(w) { seen <<- c(seen, conditionMessage(w)); invokeRestart("muffleWarning") }),
                    error = function(e) { seen <<- c(seen, paste("ERROR:", conditionMessage(e))); NULL })
  list(value = value, notes = clean(paste(unique(seen), collapse = " | ")))
}
ways <- list(default = list(), lp_primal = list(implementation = "lpSolveAPI", linear_program = "primal"),
             lp_dual = list(implementation = "lpSolveAPI", linear_program = "dual"))
rows <- paste(c("case", as.vector(outer(c("outcome", "time_class", "notes"), names(ways), function(a, b) paste(b, a, sep = "_"))),
                as.vector(outer(c("lambda", "converged", "notes"), c("glm", "strict"), function(a, b) paste(b, a, sep = "_"))), "seconds"), collapse = "\t")
for (f in sort(list.files(args[1], pattern = "\\.csv$", full.names = TRUE))) {
  d <- read.csv(f); row <- sub("\\.csv$", "", basename(f)); begin <- proc.time()[["elapsed"]]; spent <- 0
  for (w in names(ways)) {
    got <- quiet(glm(y ~ t, data = d, family = poisson(), method = "detect_separation", control = ways[[w]]))
    row <- c(row, if (is.null(got$value)) "ERROR" else as.character(got$value$outcome),
             if (is.null(got$value)) "" else as.character(got$value$classification["t"]), got$notes)
    if (w == "default") spent <- proc.time()[["elapsed"]] - begin
  }
  for (setting in c("default", "strict")) {
    begin <- proc.time()[["elapsed"]]
    control <- if (setting == "strict") glm.control(epsilon = 1e-14, maxit = 200) else glm.control()
    got <- quiet(glm(y ~ t, data = d, family = poisson(), control = control))
    value <- if (is.null(got$value)) NA else -coef(got$value)[["t"]]
    row <- c(row, if (is.na(value)) "" else sprintf("%.17g", value), if (is.null(got$value)) "ERROR" else as.character(got$value$converged), got$notes)
    if (setting == "default") spent <- spent + proc.time()[["elapsed"]] - begin
  }
  rows <- c(rows, paste(c(row, sprintf("%.4f", spent)), collapse = "\t"))
}
writeLines(rows, args[2])

# Several factors. The right answer follows from the construction of each table.
g <- expand.grid(treated = 0:1, old = 0:1, male = 0:1)
base <- c(14, 6, 9, 4, 11, 5, 8, 3)
cases <- list(
  "all cells have events" = list(d = cbind(g, y = base), truth = FALSE),
  "no events among treated" = list(d = cbind(g, y = ifelse(g$treated == 1, 0, base)), truth = TRUE),
  "no events among old men" = list(d = cbind(g, y = ifelse(g$old == 1 & g$male == 1, 0, base)), truth = FALSE),
  "the same, with interaction" = list(d = cbind(g, y = ifelse(g$old == 1 & g$male == 1, 0, base)), truth = TRUE, f = y ~ treated + old * male),
  "no events in two factors" = list(d = cbind(g, y = ifelse(g$treated == 1 | g$old == 1, 0, base)), truth = TRUE))
rows <- "problem\ttruth_infinite\tanswer"
for (n in names(cases)) {
  k <- cases[[n]]; model <- if (is.null(k$f)) y ~ treated + old + male else k$f
  got <- quiet(glm(model, data = k$d, family = poisson(), method = "detect_separation"))
  rows <- c(rows, paste(n, k$truth, if (is.null(got$value)) "ERROR" else got$value$outcome, sep = "\t"))
}
writeLines(rows, args[3])
print(sessionInfo())
