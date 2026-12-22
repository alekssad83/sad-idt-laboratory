# E6: R glm on the E6 tables, default and strict settings. Usage: Rscript others.R CASE_FOLDER OUT.tsv
args <- commandArgs(trailingOnly = TRUE)
rows <- "case\ttool\tsetting\tlambda\tsays_ok\twarnings\terror"
clean <- function(s) substr(gsub("[\t\r\n]+", " ", s), 1, 160)
for (f in sort(list.files(args[1], pattern = "\\.csv$", full.names = TRUE))) {
  case <- sub("\\.csv$", "", basename(f))
  d <- read.csv(f)
  for (setting in c("default", "strict")) {
    seen <- character(0)
    control <- if (setting == "strict") glm.control(epsilon = 1e-14, maxit = 200) else glm.control()
    row <- tryCatch({
      fit <- withCallingHandlers(glm(y ~ t, data = d, family = poisson, control = control),
        warning = function(w) { seen <<- c(seen, conditionMessage(w)); invokeRestart("muffleWarning") })
      value <- -coef(fit)[["t"]]
      c(case, "R_glm", setting, if (is.na(value)) "" else sprintf("%.17g", value),
        if (isTRUE(fit$converged)) "True" else "False", clean(paste(unique(seen), collapse = " | ")), "")
    }, error = function(e) c(case, "R_glm", setting, "", "False", clean(paste(unique(seen), collapse = " | ")), clean(conditionMessage(e))))
    rows <- c(rows, paste(row, collapse = "\t"))
  }
}
writeLines(rows, args[2])
