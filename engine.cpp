#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

using namespace std;

struct Bar {
    string day, id, symbol, sector;
    double open, high, low, close, volume, delivery, turnover, index, split, dividend;
    int blocked, event;
};

struct Point {
    double volume, delivery, turnover, close, ret;
};

// Risk groups for a sensitivity check only. No issuer industry is inferred.
struct Factors {
    vector<string> names;
    deque<vector<double>> returns;
    vector<double> previous;
    ifstream file;

    explicit Factors(const char* path) {
        if (!path) return;
        file.open(path);
        if (!file) throw runtime_error("Cannot read index history");
        string line, name;
        getline(file, line);
        istringstream header(line);
        while (header >> name) names.push_back(name);
    }

    void advance(const string& day) {
        if (names.empty()) return;
        string stamp;
        if (!(file >> stamp) || stamp != day) throw runtime_error("Index calendar mismatch");
        vector<double> levels(names.size()), moves(names.size(), NAN);
        for (size_t i = 0; i < names.size(); ++i) {
            if (!(file >> levels[i])) throw runtime_error("Missing index");
            if (!previous.empty() && previous[i] > 0 && levels[i] > 0)
                moves[i] = levels[i]/previous[i]-1;
        }
        previous = std::move(levels);
        returns.push_back(std::move(moves));
        if (returns.size() > 60) returns.pop_front();
    }

    string group(const deque<Point>& history) const {
        if (returns.size() != 60) return "UNKNOWN";
        double best = -INFINITY;
        size_t selected = 0;
        for (size_t k = 1; k < names.size(); ++k) {
            double sumX = 0, sumY = 0, cross = 0, square = 0, squareY = 0;
            for (int i = 0; i < 60; ++i) {
                double x = returns[i][k] - returns[i][0];
                double y = history[history.size()-60+i].ret - returns[i][0];
                sumX += x;
                sumY += y;
                cross += x*y;
                square += x*x;
                squareY += y*y;
            }
            double variance = square - sumX*sumX/60;
            double varianceY = squareY - sumY*sumY/60;
            if (!(variance > 1e-15 && varianceY > 1e-15)) continue;
            double score = (cross - sumX*sumY/60) / sqrt(variance*varianceY);
            if (score > best) {
                best = score;
                selected = k;
            }
        }
        return selected ? names[selected] : "UNKNOWN";
    }
};

struct History {
    deque<Point> points;
    int last = -1;

    double median(int window, double Point::*field) const {
        vector<double> values;
        for (auto it = points.end() - window; it != points.end(); ++it)
            values.push_back((*it).*field);
        sort(values.begin(), values.end());
        return (values[window/2 - 1] + values[window/2]) / 2;
    }

    double volatility() const {
        double sum = 0, squares = 0;
        for (auto it = points.end() - 20; it != points.end(); ++it) {
            sum += it->ret;
            squares += it->ret * it->ret;
        }
        return sqrt(max(0.0, squares / 20 - pow(sum / 20, 2)));
    }
};

struct Feature {
    Bar bar;
    double liquidity, rvol, rdel, excess, vol;
    bool signal() const { return excess > 0 && rvol > 1 && rdel > 1; }
    double location() const {
        return bar.high == bar.low ? .5 : (bar.close-bar.low)/(bar.high-bar.low);
    }
};

// Match before seeing any subsequent observations. Calipers limit extrapolation.
double distance(const Feature& a, const Feature& b) {
    if (a.bar.sector != b.bar.sector || b.excess <= 0 || b.rvol <= 1 || b.rdel > 1)
        return INFINITY;
    double price = abs(a.excess - b.excess) / .02;
    double volume = abs(log(a.rvol / b.rvol)) / log(2.);
    double liquid = abs(log(a.liquidity / b.liquidity)) / log(4.);
    double risk = abs(a.vol - b.vol) / .015;
    double delivery = abs(a.bar.delivery-b.bar.delivery) / 15;
    double location = abs(a.location()-b.location()) / .25;
    if (max({price, volume, liquid, risk, delivery, location}) > 1) return INFINITY;
    return price*price + volume*volume + liquid*liquid + risk*risk + delivery*delivery + location*location;
}

class Batcher {
    Factors factors;
    int warmup, limit, session = 0;
    double priorIndex = 0;
    map<string, History> histories;

public:
    Batcher(int warm, int size, const char* path) : factors(path), warmup(warm), limit(size) {
        if (warm < 60 || size < 1) throw runtime_error("invalid warmup or universe");
        cout << "day\tid\tsymbol\tsector\tliquidity\trvol\trdel\texcess\tvol\tsignal\tcontrol\tevent\tdelivery\tlocation\tret\n"
             << setprecision(14);
    }

    void process(const vector<Bar>& bars) {
        if (bars.empty()) return;
        vector<Feature> ranked;
        for (const Bar& b : bars) {
            auto& hist = histories[b.id];
            if (hist.last == session || b.index != bars.front().index)
                throw runtime_error("duplicate security or inconsistent index");
            if (hist.last != session - 1) hist.points.clear();
            hist.last = session;
            auto& points = hist.points;
            if (b.split != 1) {
                for (Point& p : points) {
                    p.close /= b.split;
                    p.volume *= b.split;
                }
            }
            double ret = points.empty() ? 0 : b.close / points.back().close - 1;
            if (int(points.size()) >= warmup &&
                none_of(points.end() - 20, points.end(), [](const Point& p) { return p.delivery < 0; })) {
                double liquidity = hist.median(60, &Point::turnover);
                double volume = hist.median(20, &Point::volume);
                double delivery = hist.median(20, &Point::delivery);
                double excess = ret - (b.index / priorIndex - 1);
                if (min({liquidity, volume, delivery}) > 0)
                    ranked.push_back({b, liquidity, b.volume / volume,
                                      b.delivery / delivery, excess, hist.volatility()});
            }
        }
        sort(ranked.begin(), ranked.end(), [](const Feature& a, const Feature& b) {
            if (a.liquidity != b.liquidity) return a.liquidity > b.liquidity;
            return a.bar.id < b.bar.id;
        });
        if (int(ranked.size()) > limit) ranked.resize(limit);
        erase_if(ranked, [](const Feature& f){ return f.bar.delivery < 0 || f.bar.event == 2; });
        if (!factors.names.empty()) {
            for (auto& a : ranked) {
                if (a.bar.sector == "UNKNOWN")
                    a.bar.sector = factors.group(histories.at(a.bar.id).points);
            }
            factors.advance(bars.front().day);
        }
        for (const Bar& b : bars) {
            auto& points = histories.at(b.id).points;
            if (b.event == 2) {
                points.clear();
                continue;
            }
            double ret = points.empty() ? 0 : b.close / points.back().close - 1;
            points.push_back({b.volume, b.delivery, b.turnover, b.close, ret});
            if (int(points.size()) > warmup) points.pop_front();
        }
        set<string> used;
        for (const auto& a : ranked) {
            string match = "-";
            if (a.signal()) {
                double best = INFINITY;
                for (const auto& b : ranked) {
                    if (used.contains(b.bar.id)) continue;
                    double score = distance(a, b);
                    if (score < best) {
                        best = score;
                        match = b.bar.id;
                    }
                }
                if (match != "-") used.insert(match);
            }
            cout << a.bar.day << '\t' << a.bar.id << '\t' << a.bar.symbol << '\t'
                 << a.bar.sector << '\t' << a.liquidity << '\t' << a.rvol << '\t'
                 << a.rdel << '\t' << a.excess << '\t' << a.vol << '\t'
                 << a.signal() << '\t' << match << '\t' << a.bar.event << '\t'
                 << a.bar.delivery << '\t' << a.location() << '\t' << a.excess + (a.bar.index/priorIndex-1) << '\n';
        }
        priorIndex = bars.front().index;
        ++session;
    }
};

int main(int argc, char** argv) try {
    if (argc != 3 && argc != 4) throw runtime_error("usage: flow WARMUP UNIVERSE [FACTOR_FILE] < sorted.tsv");
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    Batcher engine(stoi(argv[1]), stoi(argv[2]), argc == 4 ? argv[3] : nullptr);
    char line[4096];
    vector<Bar> batch;
    while (fgets(line, sizeof(line), stdin)) {
        Bar b;
        char day[16], id[128], symbol[128], sector[128], extra;
        int count = sscanf(line, "%15s %127s %127s %127s %lf %lf %lf %lf %lf %lf %lf %lf %lf %lf %d %d %c",
            day, id, symbol, sector, &b.open, &b.high, &b.low, &b.close, &b.volume, &b.delivery,
            &b.turnover, &b.index, &b.split, &b.dividend, &b.blocked, &b.event, &extra);
        if (count != 16) throw runtime_error("malformed bar: " + string(line));
        b.day = day;
        b.id = id;
        b.symbol = symbol;
        b.sector = sector;
        if (!batch.empty() && b.day != batch.front().day) {
            if (b.day < batch.front().day) throw runtime_error("out of order");
            engine.process(batch);
            batch.clear();
        }
        batch.push_back(b);
    }
    if (batch.empty()) throw runtime_error("empty market");
    engine.process(batch);
    return 0;
} catch (const exception& error) {
    cerr << error.what() << '\n';
    return 1;
}
