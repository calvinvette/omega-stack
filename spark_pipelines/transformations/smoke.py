from pyspark import pipelines as dp
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.functions import current_timestamp, lit

spark: SparkSession


@dp.materialized_view(name="pipeline_smoke")
def pipeline_smoke() -> DataFrame:
    return (
        spark.range(1)
        .select(
            lit("spark-declarative-pipelines").alias("pipeline"),
            lit("rustfs").alias("storage"),
            lit("delta").alias("format"),
            current_timestamp().alias("processed_at"),
        )
    )
