# E5: R glm with the strict settings fixed in PROTOCOL_E4_E5.md.
# Usage: Rscript strict_r.R CRD_FOLDER OUT.tsv
args <- commandArgs(trailingOnly = TRUE)
rows <- "case\ttool\tstatus\tlambda\tflags\terror"
for (f in sort(list.files(args[1], pattern = "^L.*\\.csv$", full.names = TRUE))) {
  case <- paste0("CRD-", sub("\\.csv$", "", basename(f)))
  d <- read.csv(f, colClasses = c("character", "character"))
  x <- suppressWarnings(as.numeric(d[[1]])); y <- suppressWarnings(as.numeric(d[[2]]))
  row <- tryCatch({
    fit <- suppressWarnings(glm(y ~ x, family = poisson, control = glm.control(epsilon = 1e-14, maxit = 200)))
    c(case, "R_glm", "OK", sprintf("%.17g", -coef(fit)[[2]]), paste0("converged=", fit$converged), "")
  }, error = function(e) c(case, "R_glm", "ERROR", "", "", gsub("[\t\r\n]+", " ", conditionMessage(e))))
  rows <- c(rows, paste(row, collapse = "\t"))
}
writeLines(rows, args[2])
