// tools/report_gen.cpp — nightly report, written before the port.
// Builds with -std=c++14 (which QNX 8.0 no longer supports).
#include <cstdio>
#include <string>
#include <vector>

struct Row {
    std::string sensor;
    double average;
};

int main(int argc, char **argv)
{
    std::vector<Row> rows{{"press", 101.3}, {"temp", 41.7}};

    if (argc > 1) {
        rows.push_back({"extra", 0.0});
    }
    for (const auto &row : rows) {
        std::printf("%-8s %8.3f\n", row.sensor.c_str(), row.average);
    }
    return 0;
}
