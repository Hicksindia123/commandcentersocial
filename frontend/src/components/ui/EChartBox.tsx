import ReactECharts from "echarts-for-react";

export function EChartBox({
  option,
  height = 300,
}: {
  option: Record<string, unknown>;
  height?: number;
}) {
  return (
    <ReactECharts
      option={option}
      style={{ height: `${height}px`, width: "100%" }}
      opts={{ renderer: "canvas" }}
      notMerge={true}
    />
  );
}
