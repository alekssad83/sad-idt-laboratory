# compare_r_001.R — E1 и E3: сырые результаты R glm(family = poisson), настройки по умолчанию.
# Ничего не оценивает. Запуск: Rscript compare_r_001.R CRD_DIR E3_CSV_DIR OUT_TSV
# Автор: Claude (чат), 2026-12-02.
args <- commandArgs(trailingOnly = TRUE)
files <- c(list.files(args[1], pattern = "\\.csv$", full.names = TRUE),
           list.files(args[2], pattern = "\\.csv$", full.names = TRUE))
clean <- function(s) substr(gsub("[\t\r\n]", " ", s), 1, 1500)
fmt <- function(x) if (is.null(x) || length(x) == 0) "" else sprintf("%.17g", x)
rows <- character(0)
for (f in files) {
  case <- sub("\\.csv$", "", basename(f))
  if (grepl("^L[0-9]", case)) case <- paste0("CRD-", case)
  d <- read.csv(f, colClasses = c("character", "character"))
  t <- suppressWarnings(as.numeric(d$t)); y <- suppressWarnings(as.numeric(d$y))
  warns <- character(0); err <- ""
  t0 <- proc.time()[["elapsed"]]
  fit <- tryCatch(
    withCallingHandlers(glm(y ~ t, family = poisson),
      warning = function(w) { warns <<- c(warns, conditionMessage(w)); invokeRestart("muffleWarning") }),
    error = function(e) { err <<- conditionMessage(e); NULL })
  sec <- proc.time()[["elapsed"]] - t0
  if (is.null(fit)) {
    line <- c(case, nrow(d), "", "ERROR", "", "", "", "", "", "", length(warns), clean(paste(unique(warns), collapse = " | ")), clean(err), sprintf("%.4f", sec))
  } else {
    co <- coef(fit); se <- tryCatch(sqrt(diag(vcov(fit))), error = function(e) c(NA, NA))
    line <- c(case, nrow(d), length(fit$y), "OK", fmt(-co[[2]]), fmt(co[[1]]), fmt(se[[2]]), fmt(se[[1]]),
              fit$converged, fit$boundary, length(warns), clean(paste(unique(warns), collapse = " | ")), "", sprintf("%.4f", sec))
  }
  rows <- c(rows, paste(line, collapse = "\t"))
  cat(case, "готово\n")
}
hdr <- paste(c("case", "n_rows", "rows_used", "status", "lambda", "lnA", "se_lambda", "se_lnA",
               "converged", "boundary", "n_warnings", "warnings", "error", "seconds"), collapse = "\t")
writeLines(c(hdr, rows), args[3])
cat(R.version.string, "\n")
